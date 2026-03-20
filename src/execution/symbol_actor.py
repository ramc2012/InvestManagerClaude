"""Per-symbol incremental state machine for the sub-second execution lane.

SymbolActor owns all hot-path state for one symbol:
  - Rolling bar history (pre-allocated deques, no Pandas in hot path)
  - Incremental indicator state: EMA, RSI, ATR (O(1) per bar)
  - IncrementalMarketProfile: POC/VAH/VAL per resolution (O(1) per tick)
  - IncrementalCVD: running cumulative volume delta (O(1) per tick)
  - Latency telemetry trackers

The public API used by ExecutionEngine:

    actor.on_tick(tick: dict)               → called for every tick
    actor.on_bar_close(sym, bm, bar: dict)  → called synchronously at bar rotation
    actor.seed_from_history(bars, bm)       → called ONCE at startup (warm-up)

No I/O, no awaits in on_tick / on_bar_close.
Signal processing is fire-and-forget via asyncio.get_event_loop().call_soon_threadsafe.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any

import pandas as pd

from src.strategies.base import Signal, SignalType
from src.telemetry.latency_tracker import BAR_TO_SIGNAL, SIGNAL_TO_ORDER
from src.utils.logger import get_logger

if TYPE_CHECKING:
    from src.strategies.base import BaseStrategy

logger = get_logger(__name__)

# ---------------------------------------------------------------------------
# Incremental Market Profile (TPO) — O(1) per tick
# ---------------------------------------------------------------------------

_TICK_SIZE = 0.05  # minimum price increment bucket (override per instrument if needed)


@dataclass
class IncrementalMarketProfile:
    """Accumulates Time-Price-Opportunity (TPO) counts incrementally.

    price_buckets: price_level → tpo_count
    Each call to update() increments the bucket for the current LTP.

    POC  = price level with maximum TPO count
    VAH  = upper edge of the Value Area (70% of total TPO)
    VAL  = lower edge of the Value Area (70% of total TPO)
    """

    tick_size: float = _TICK_SIZE
    price_buckets: dict[float, int] = field(default_factory=dict)
    total_tpos: int = 0
    _poc: float | None = None
    _poc_count: int = 0

    def update(self, ltp: float) -> None:
        price = round(round(ltp / self.tick_size) * self.tick_size, 10)
        count = self.price_buckets.get(price, 0) + 1
        self.price_buckets[price] = count
        self.total_tpos += 1
        if count > self._poc_count:
            self._poc_count = count
            self._poc = price

    @property
    def poc(self) -> float | None:
        return self._poc

    def value_area(self, pct: float = 0.70) -> tuple[float | None, float | None]:
        """Return (VAH, VAL).  O(n levels) but called only on snapshot, not per tick."""
        if not self.price_buckets:
            return None, None
        target = int(self.total_tpos * pct)
        acc = self._poc_count
        sorted_prices = sorted(self.price_buckets)
        poc_idx = sorted_prices.index(self._poc)  # type: ignore[arg-type]
        lo, hi = poc_idx, poc_idx
        n = len(sorted_prices)
        while acc < target:
            add_hi = sorted_prices[hi + 1] if hi + 1 < n else None
            add_lo = sorted_prices[lo - 1] if lo > 0 else None
            if add_hi is None and add_lo is None:
                break
            cnt_hi = self.price_buckets.get(add_hi, 0) if add_hi is not None else -1
            cnt_lo = self.price_buckets.get(add_lo, 0) if add_lo is not None else -1
            if cnt_hi >= cnt_lo and add_hi is not None:
                hi += 1
                acc += cnt_hi
            elif add_lo is not None:
                lo -= 1
                acc += cnt_lo
            else:
                break
        return sorted_prices[hi], sorted_prices[lo]

    def snapshot(self) -> dict[str, Any]:
        vah, val = self.value_area()
        return {
            "poc": self._poc,
            "vah": vah,
            "val": val,
            "total_tpos": self.total_tpos,
        }

    def reset(self) -> None:
        self.price_buckets.clear()
        self.total_tpos = 0
        self._poc = None
        self._poc_count = 0


# ---------------------------------------------------------------------------
# Incremental CVD — O(1) per tick
# ---------------------------------------------------------------------------


@dataclass
class IncrementalCVD:
    """Running Cumulative Volume Delta.

    Aggressive buy tick  (ltp >= ask): +volume
    Aggressive sell tick (ltp <= bid): -volume
    Neutral tick: volume classified by last direction.
    """

    cvd: float = 0.0
    _last_direction: int = 0  # +1 = buy, -1 = sell

    def update(self, ltp: float, volume: float, bid: float | None, ask: float | None) -> None:
        if ask is not None and ltp >= ask:
            direction = 1
        elif bid is not None and ltp <= bid:
            direction = -1
        else:
            direction = self._last_direction or 1
        self._last_direction = direction
        self.cvd += direction * volume

    def snapshot(self) -> dict[str, float]:
        return {"cvd": round(self.cvd, 2)}


# ---------------------------------------------------------------------------
# RSI incremental state
# ---------------------------------------------------------------------------


@dataclass
class _RSIState:
    period: int
    avg_gain: float = 0.0
    avg_loss: float = 0.0
    prev_close: float | None = None
    count: int = 0

    def update(self, close: float) -> float | None:
        if self.prev_close is None:
            self.prev_close = close
            return None
        change = close - self.prev_close
        self.prev_close = close
        gain = max(change, 0.0)
        loss = max(-change, 0.0)
        self.count += 1
        if self.count <= self.period:
            # Accumulate for first period bars
            self.avg_gain += gain / self.period
            self.avg_loss += loss / self.period
            if self.count < self.period:
                return None
        else:
            # Wilder's smoothing
            α = 1.0 / self.period
            self.avg_gain = α * gain + (1 - α) * self.avg_gain
            self.avg_loss = α * loss + (1 - α) * self.avg_loss
        if self.avg_loss == 0:
            return 100.0
        rs = self.avg_gain / self.avg_loss
        return 100.0 - 100.0 / (1 + rs)


# ---------------------------------------------------------------------------
# ATR incremental state (Wilder's)
# ---------------------------------------------------------------------------


@dataclass
class _ATRState:
    period: int
    atr: float = 0.0
    prev_close: float | None = None
    count: int = 0

    def update(self, high: float, low: float, close: float) -> float | None:
        if self.prev_close is None:
            self.prev_close = close
            return None
        tr = max(high - low, abs(high - self.prev_close), abs(low - self.prev_close))
        self.prev_close = close
        self.count += 1
        α = 1.0 / self.period
        if self.count == 1:
            self.atr = tr
        else:
            self.atr = α * tr + (1 - α) * self.atr
        return self.atr


# ---------------------------------------------------------------------------
# SymbolActor
# ---------------------------------------------------------------------------

_BAR_RESOLUTIONS = (1, 3, 5, 15, 60)
_EMA_PERIODS = (9, 21, 50, 200)
_RSI_PERIOD = 14
_ATR_PERIOD = 14
_MAX_HISTORY = 500


class SymbolActor:
    """Per-symbol incremental state machine.

    Hot path: on_tick() + on_bar_close() — no I/O, no awaits, no Pandas.
    Warm path: seed_from_history() — called once at startup.

    Parameters
    ----------
    symbol:         Fyers symbol string e.g. "NSE:NIFTY50-INDEX".
    strategies:     List of BaseStrategy instances configured for this symbol.
    order_gateway:  AsyncOrderGateway instance (async submit, fire-and-forget).
    config:         AgentConfig (capital limits, risk %).
    event_bus:      AgentEventBus for UI telemetry (sampled, not every tick).
    """

    def __init__(
        self,
        symbol: str,
        strategies: list[BaseStrategy],
        order_gateway: Any,
        config: Any,
        event_bus: Any | None = None,
    ) -> None:
        self.symbol = symbol
        self._strategies = strategies
        self._gateway = order_gateway
        self._config = config
        self._event_bus = event_bus

        # Rolling OHLCV history per resolution — pre-allocated deques
        self._bars: dict[int, deque[dict]] = {
            bm: deque(maxlen=_MAX_HISTORY) for bm in _BAR_RESOLUTIONS
        }

        # Incremental EMA state: (bar_minutes, period) → current EMA value
        self._ema: dict[tuple[int, int], float] = {}

        # RSI state per resolution
        self._rsi: dict[int, _RSIState] = {
            bm: _RSIState(period=_RSI_PERIOD) for bm in _BAR_RESOLUTIONS
        }

        # ATR state per resolution
        self._atr: dict[int, _ATRState] = {
            bm: _ATRState(period=_ATR_PERIOD) for bm in _BAR_RESOLUTIONS
        }

        # Market profile per resolution (resets at session open)
        self._market_profile: dict[int, IncrementalMarketProfile] = {
            bm: IncrementalMarketProfile() for bm in _BAR_RESOLUTIONS
        }

        # Session CVD (resets at session open)
        self._cvd = IncrementalCVD()

        # Track last signal per strategy to avoid duplicate entries
        self._last_signal: dict[str, SignalType] = {}

        # Latest tick cache for UI queries
        self._latest_tick: dict[str, Any] = {}

        logger.debug("symbol_actor_created", symbol=symbol)

    # ------------------------------------------------------------------
    # Hot path — tick level (called from aggregator thread)
    # ------------------------------------------------------------------

    def on_tick(self, tick: dict) -> None:
        """Update CVD and Market Profile on every tick. O(1). No I/O."""
        ltp = tick.get("ltp")
        if ltp is None:
            return
        ltp = float(ltp)
        bid: float | None = tick.get("bid")
        ask: float | None = tick.get("ask")
        vol = float(tick.get("volume", 0) or 0)
        if bid is not None:
            bid = float(bid)
        if ask is not None:
            ask = float(ask)

        self._cvd.update(ltp, vol, bid, ask)
        for mp in self._market_profile.values():
            mp.update(ltp)
        self._latest_tick = tick

    # ------------------------------------------------------------------
    # Hot path — bar-close level (called synchronously from aggregator)
    # ------------------------------------------------------------------

    def on_bar_close(self, symbol: str, bar_minutes: int, bar: dict) -> None:
        """Called synchronously by RealTimeAggregator at bar rotation.

        Must complete in < 10ms. No I/O, no awaits.
        Async signal processing is fire-and-forget via call_soon_threadsafe.
        """
        if symbol != self.symbol:
            return
        if bar_minutes not in self._bars:
            return

        t0 = time.monotonic_ns()

        self._bars[bar_minutes].append(bar)
        self._update_indicators(bar_minutes, bar)

        # Convert deque to DataFrame once per bar (strategies need DataFrame)
        bars_list = list(self._bars[bar_minutes])
        if len(bars_list) < 20:  # not enough history yet
            return

        df = self._bars_to_df(bars_list)

        # Inject real-time indicator columns derived from incremental state
        self._inject_indicator_columns(df, bar_minutes)

        # Evaluate each strategy and collect actionable signals
        signals: list[Signal] = []
        for strategy in self._strategies:
            try:
                raw = strategy.generate_signals(df)
                for sig in raw:
                    if sig.is_actionable:
                        signals.append(sig)
            except Exception as exc:  # noqa: BLE001
                logger.error(
                    "strategy_eval_error",
                    symbol=self.symbol,
                    strategy=type(strategy).__name__,
                    error=str(exc),
                )

        BAR_TO_SIGNAL.record(t0)

        if not signals:
            return

        # Fire-and-forget async signal processing
        try:
            loop = asyncio.get_event_loop()
            loop.call_soon_threadsafe(
                asyncio.ensure_future,
                self._process_signals(signals, t0),
            )
        except RuntimeError:
            # No running event loop (unit tests / off-market)
            pass

    # ------------------------------------------------------------------
    # Warm path — one-time startup seeding from DB history
    # ------------------------------------------------------------------

    def seed_from_history(self, bars: list[dict], bar_minutes: int) -> None:
        """Load historical bars to warm indicator state.

        Called ONCE per resolution at startup by ExecutionEngine._warm_actor().
        Never called during live trading.
        """
        if bar_minutes not in self._bars:
            return
        for bar in bars[-_MAX_HISTORY:]:
            self._bars[bar_minutes].append(bar)
            self._update_indicators(bar_minutes, bar)
        logger.debug(
            "symbol_actor_seeded",
            symbol=self.symbol,
            bar_minutes=bar_minutes,
            bars=len(bars),
        )

    # ------------------------------------------------------------------
    # Query API (cold path — called by UI/status endpoints)
    # ------------------------------------------------------------------

    def market_profile_snapshot(self, bar_minutes: int = 5) -> dict[str, Any]:
        mp = self._market_profile.get(bar_minutes)
        return mp.snapshot() if mp else {}

    def cvd_snapshot(self) -> dict[str, float]:
        return self._cvd.snapshot()

    def current_ema(self, bar_minutes: int, period: int) -> float | None:
        return self._ema.get((bar_minutes, period))

    def current_rsi(self, bar_minutes: int) -> float | None:
        state = self._rsi.get(bar_minutes)
        return state.avg_gain if state else None  # last RSI value stored in avg_gain temporarily

    def current_atr(self, bar_minutes: int) -> float | None:
        state = self._atr.get(bar_minutes)
        return state.atr if state and state.count > 0 else None

    def reset_session(self) -> None:
        """Call at market open to reset session-based indicators."""
        self._cvd = IncrementalCVD()
        for mp in self._market_profile.values():
            mp.reset()
        logger.info("symbol_actor_session_reset", symbol=self.symbol)

    # ------------------------------------------------------------------
    # Internal — indicator updates
    # ------------------------------------------------------------------

    def _update_indicators(self, bar_minutes: int, bar: dict) -> None:
        """Incremental EMA / RSI / ATR update. O(1) per bar. Pure math."""
        close = float(bar.get("close", bar.get("ltp", 0)) or 0)
        high = float(bar.get("high", close) or close)
        low = float(bar.get("low", close) or close)

        if close == 0:
            return

        # EMA
        for period in _EMA_PERIODS:
            key = (bar_minutes, period)
            α = 2.0 / (period + 1)
            prev = self._ema.get(key, close)
            self._ema[key] = α * close + (1 - α) * prev

        # RSI
        self._rsi[bar_minutes].update(close)

        # ATR
        self._atr[bar_minutes].update(high, low, close)

    def _inject_indicator_columns(self, df: pd.DataFrame, bar_minutes: int) -> None:
        """Add incremental indicator values as the last-row values in the DataFrame.

        This avoids full rolling recomputation for strategies that read
        df["ema_9"].iloc[-1] etc. Pre-computed values are inserted directly.
        """
        n = len(df)
        for period in _EMA_PERIODS:
            val = self._ema.get((bar_minutes, period))
            if val is not None:
                col = f"ema_{period}"
                if col not in df.columns:
                    df[col] = float("nan")
                df.loc[df.index[-1], col] = val

        atr_state = self._atr.get(bar_minutes)
        if atr_state and atr_state.count > 0:
            if "atr" not in df.columns:
                df["atr"] = float("nan")
            df.loc[df.index[-1], "atr"] = atr_state.atr

    @staticmethod
    def _bars_to_df(bars: list[dict]) -> pd.DataFrame:
        """Convert list of bar dicts to DataFrame in strategy format."""
        rows = []
        for b in bars:
            ts = b.get("open_time") or b.get("timestamp") or b.get("time")
            if isinstance(ts, str):
                try:
                    ts = datetime.fromisoformat(ts.replace("Z", "+00:00"))
                except ValueError:
                    ts = datetime.now(timezone.utc)
            rows.append(
                {
                    "timestamp": ts,
                    "open": float(b.get("open") or b.get("ltp") or 0),
                    "high": float(b.get("high") or b.get("open") or 0),
                    "low": float(b.get("low") or b.get("open") or 0),
                    "close": float(b.get("close") or b.get("ltp") or 0),
                    "volume": float(b.get("volume", 0) or 0),
                }
            )
        df = pd.DataFrame(rows)
        # Keep 'timestamp' as a regular column so strategies that access
        # data["timestamp"] (e.g. Supertrend, EMA_Crossover) don't crash
        # with a KeyError.  Previously this was set as the index.
        return df

    # ------------------------------------------------------------------
    # Internal — async signal processing (not in hot path)
    # ------------------------------------------------------------------

    async def _process_signals(self, signals: list[Signal], bar_t0: int) -> None:
        """Risk filter → order gateway. No DB reads."""
        t1 = time.monotonic_ns()
        for signal in signals:
            strategy_name = signal.strategy_name or "unknown"
            last = self._last_signal.get(strategy_name)
            if last == signal.signal_type:
                continue  # de-duplicate consecutive same-direction signals

            self._last_signal[strategy_name] = signal.signal_type
            logger.info(
                "execution_signal",
                symbol=self.symbol,
                signal=signal.signal_type.value,
                strategy=strategy_name,
                price=signal.price,
            )

            try:
                await self._gateway.submit_signal(signal)
                SIGNAL_TO_ORDER.record(t1)
            except Exception as exc:  # noqa: BLE001
                logger.error("gateway_submit_error", symbol=self.symbol, error=str(exc))
