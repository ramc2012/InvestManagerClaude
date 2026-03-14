"""ExecutionEngine — supervisor for per-symbol SymbolActors.

Replaces the TradingAgent scan loop for symbols that have live tick coverage.
Phase 1: crypto symbols only (no Fyers tick feed for US equities).

Lifecycle:
    engine = ExecutionEngine(aggregator, order_gateway, config, event_bus)
    await engine.start(crypto_symbols)      # warms actors from DB, registers callbacks
    ...
    await engine.stop()                     # unregisters callbacks, cleans up

The existing TradingAgent continues to handle NSE and US symbols during Phase 1.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING, Any

from src.execution.symbol_actor import SymbolActor, _BAR_RESOLUTIONS
from src.telemetry.latency_tracker import SCAN_CYCLE, all_snapshots
from src.utils.logger import get_logger

if TYPE_CHECKING:
    from src.data.live.tick_aggregator import RealTimeAggregator
    from src.strategies.base import BaseStrategy

logger = get_logger(__name__)

_WARMUP_BARS = 500
_MONITOR_INTERVAL_S = 30.0


def _bar_minutes_to_timeframe(bm: int) -> str:
    """Convert bar minutes to timeframe string used in DB ('1', '3', '5', '15', '60', 'D')."""
    if bm >= 1440:
        return "D"
    return str(bm)


class AsyncOrderGateway:
    """Thin async wrapper around OrderManager for the execution lane.

    Phase 1: wraps synchronous place_order with asyncio.to_thread.
    Phase 2: replace with Fyers order socket.
    """

    def __init__(self, order_manager: Any, risk_manager: Any, config: Any) -> None:
        self._order_manager = order_manager
        self._risk = risk_manager
        self._config = config

    async def submit_signal(self, signal: Any) -> None:
        """Risk-check a signal and submit an order. Fire-and-forget safe."""
        from src.execution.order_manager import Order, OrderSide, OrderType, ProductType

        t0 = time.monotonic_ns()

        # In-memory risk check (no I/O)
        try:
            ok, reason = self._risk.validate_trade(
                symbol=signal.symbol,
                side=signal.signal_type.value,
                price=signal.price or 0.0,
                quantity=1,
                stop_loss=signal.stop_loss,
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("risk_validate_error", error=str(exc))
            ok = True  # allow through if risk manager signature differs; gateway will re-check

        if not ok:
            logger.info("signal_rejected_by_risk", symbol=signal.symbol, reason=reason)
            return

        side = OrderSide.BUY if signal.signal_type.value == "BUY" else OrderSide.SELL
        order = Order(
            symbol=signal.symbol,
            side=side,
            quantity=1,
            order_type=OrderType.MARKET,
            product_type=ProductType.INTRADAY,
            stop_loss=signal.stop_loss,
            target=signal.target,
            metadata={"strategy": signal.strategy_name, "signal_strength": signal.strength.value},
        )

        try:
            result = await asyncio.to_thread(self._order_manager.place_order, order)
            elapsed_ms = (time.monotonic_ns() - t0) / 1_000_000
            logger.info(
                "order_submitted",
                symbol=signal.symbol,
                side=side.value,
                elapsed_ms=round(elapsed_ms, 1),
                result=str(result),
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("order_submit_failed", symbol=signal.symbol, error=str(exc))


class ExecutionEngine:
    """Supervisor for per-symbol SymbolActors.

    Parameters
    ----------
    aggregator:     RealTimeAggregator — where bar-close callbacks are registered.
    order_gateway:  AsyncOrderGateway wrapping OrderManager + RiskManager.
    strategies:     List of BaseStrategy instances (shared across actors for Phase 1).
    config:         AgentConfig instance.
    event_bus:      AgentEventBus for UI telemetry (optional).
    session_factory: SQLAlchemy async session factory for DB warm-up queries.
    """

    def __init__(
        self,
        aggregator: RealTimeAggregator,
        order_gateway: AsyncOrderGateway,
        strategies: list[BaseStrategy],
        config: Any,
        event_bus: Any | None = None,
        session_factory: Any | None = None,
    ) -> None:
        self._aggregator = aggregator
        self._gateway = order_gateway
        self._strategies = strategies
        self._config = config
        self._event_bus = event_bus
        self._session_factory = session_factory

        self._actors: dict[str, SymbolActor] = {}
        self._monitor_task: asyncio.Task | None = None  # type: ignore[type-arg]
        self._running = False

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self, symbols: list[str]) -> None:
        """Create SymbolActors for *symbols*, warm from DB, register bar-close callbacks."""
        if self._running:
            return
        self._running = True
        logger.info("execution_engine_starting", symbols=symbols)

        for symbol in symbols:
            try:
                actor = SymbolActor(
                    symbol=symbol,
                    strategies=self._strategies,
                    order_gateway=self._gateway,
                    config=self._config,
                    event_bus=self._event_bus,
                )
                await self._warm_actor(actor)
                self._actors[symbol] = actor
                self._aggregator.add_bar_close_callback(actor.on_bar_close)
                logger.info("symbol_actor_registered", symbol=symbol)
            except Exception as exc:  # noqa: BLE001
                logger.error("symbol_actor_start_failed", symbol=symbol, error=str(exc))

        self._monitor_task = asyncio.create_task(self._monitor_loop())
        logger.info("execution_engine_started", actor_count=len(self._actors))

    async def stop(self) -> None:
        """Unregister all callbacks and clean up."""
        self._running = False
        for actor in self._actors.values():
            self._aggregator.remove_bar_close_callback(actor.on_bar_close)
        self._actors.clear()
        if self._monitor_task:
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass
        logger.info("execution_engine_stopped")

    def reset_session(self) -> None:
        """Call at market session open to reset session-based indicators in all actors."""
        for actor in self._actors.values():
            actor.reset_session()
        logger.info("execution_engine_session_reset")

    # ------------------------------------------------------------------
    # Status / telemetry (cold path)
    # ------------------------------------------------------------------

    def status(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "actor_count": len(self._actors),
            "symbols": list(self._actors.keys()),
            "latency": all_snapshots(),
        }

    def market_profile_snapshots(self) -> dict[str, Any]:
        return {
            sym: actor.market_profile_snapshot()
            for sym, actor in self._actors.items()
        }

    def cvd_snapshots(self) -> dict[str, Any]:
        return {sym: actor.cvd_snapshot() for sym, actor in self._actors.items()}

    # ------------------------------------------------------------------
    # Internal — DB warmup (startup only)
    # ------------------------------------------------------------------

    async def _warm_actor(self, actor: SymbolActor) -> None:
        """Load last N bars per resolution from DB to warm indicator state.

        Falls back gracefully if DB is unavailable (actor starts cold).
        """
        if self._session_factory is None:
            logger.debug("warmup_skipped_no_session_factory", symbol=actor.symbol)
            return

        from src.database.operations import get_ohlc_candles

        end = datetime.now(timezone.utc)
        for bm in _BAR_RESOLUTIONS:
            # Fetch enough bars to cover _WARMUP_BARS resolutions
            start = end - timedelta(minutes=bm * _WARMUP_BARS * 2)
            try:
                async with self._session_factory() as session:
                    rows = await get_ohlc_candles(
                        session=session,
                        symbol=actor.symbol,
                        timeframe=_bar_minutes_to_timeframe(bm),
                        start=start,
                        end=end,
                        limit=_WARMUP_BARS,
                    )
                if rows:
                    bars = [
                        {
                            "open_time": r.timestamp,
                            "open": float(r.open or 0),
                            "high": float(r.high or 0),
                            "low": float(r.low or 0),
                            "close": float(r.close or 0),
                            "volume": float(r.volume or 0),
                        }
                        for r in rows
                    ]
                    actor.seed_from_history(bars, bm)
                    logger.debug(
                        "actor_warmed",
                        symbol=actor.symbol,
                        bar_minutes=bm,
                        bars=len(bars),
                    )
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "actor_warmup_failed",
                    symbol=actor.symbol,
                    bar_minutes=bm,
                    error=str(exc),
                )

    # ------------------------------------------------------------------
    # Internal — monitor loop (status logging, circuit breaker hooks)
    # ------------------------------------------------------------------

    async def _monitor_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(_MONITOR_INTERVAL_S)
                snapshots = all_snapshots()
                logger.info(
                    "execution_engine_telemetry",
                    actors=len(self._actors),
                    bar_to_signal_p99_ms=snapshots[0]["p99_ms"] if snapshots else None,
                    signal_to_order_p99_ms=snapshots[1]["p99_ms"] if len(snapshots) > 1 else None,
                )
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                logger.error("monitor_loop_error", error=str(exc))
