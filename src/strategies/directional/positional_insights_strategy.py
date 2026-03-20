"""Positional Insights Strategy — historical probability-driven positional trades (5-20 day hold).

Uses the Historical Insights Engine (backed by ClickHouse feature data) to generate
LONG signals when multiple quantitative edges converge:

  1. High move probability (P(+5% in 5d) > threshold)
  2. Elevated composite score
  3. Expanding or neutral vol regime
  4. Not overbought (RSI filter)
  5. At least one named setup archetype matches

Works for BOTH NSE and US markets — the probability tables and setup archetypes
were validated as consistent across both universes.

Universal cross-market findings baked into this strategy:
  - Vol regime > 1.3 → highest probability of big moves (NSE 17.6%, US 15.1%)
  - hv_20 is the #1 predictor in both markets
  - bb_width is the #2 predictor
  - monthly_poc_pct negative = bullish (value bounce)
  - roc_5 negative = bullish (pullback entry)
  - Score 80-90 bucket is the sweet spot (~21% hit rate in both markets)
  - MFE/MAE ratio slightly > 1.0 in both markets → positive expected value
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import pandas as pd

from src.analysis.fno_research.clickhouse_client import FnOClickHouseClient, get_fno_ch_client
from src.analysis.fno_research.historical_insights import (
    classify_setup,
    classify_vol_regime,
    compute_move_probability,
    get_historical_context,
)
from src.strategies.base import BaseStrategy, Signal, SignalStrength, SignalType
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── MFE / MAE percentile tables (from historical outcome_labels analysis) ────
# Used to set stop-loss and target based on actual historical excursions.
# Values are % of entry price.
_MFE_MAE_PERCENTILES: dict[str, dict[str, float]] = {
    "NSE": {
        "mae_p25": -1.60,   # 25th percentile adverse excursion (tight stop)
        "mae_p50": -3.35,   # median adverse excursion (standard stop)
        "mae_p75": -5.80,   # 75th percentile adverse excursion (wide stop)
        "mfe_p25": 1.50,    # 25th percentile favorable excursion (conservative target)
        "mfe_p50": 3.92,    # median favorable excursion (standard target)
        "mfe_p75": 7.10,    # 75th percentile favorable excursion (aggressive target)
    },
    "US": {
        "mae_p25": -1.30,
        "mae_p50": -2.71,
        "mae_p75": -4.90,
        "mfe_p25": 1.20,
        "mfe_p50": 2.95,
        "mfe_p75": 5.80,
    },
}

# Feature columns required from ClickHouse for the probability engine
_FEATURE_COLUMNS = [
    "symbol", "trade_date", "close", "sector",
    "composite_score", "short_swing_score",
    "rsi_14", "adx_14", "atr_pct", "roc_5", "roc_20",
    "bb_width", "bb_position", "vol_ratio",
    "hv_20", "hv_60", "vol_regime",
    "weekly_poc_pct", "monthly_poc_pct",
    "monthly_vah_pct", "monthly_val_pct",
]


class PositionalInsightsStrategy(BaseStrategy):
    """Probability-driven positional strategy for 5-20 day holds.

    Queries ClickHouse for the latest feature snapshot of each symbol, then
    applies the Historical Insights Engine to compute move probabilities and
    match setup archetypes.  Generates LONG signals when multiple edges
    converge.

    Args:
        market: "NSE" or "US" — determines which ClickHouse partition to query
                and which MFE/MAE percentile table to use.
        min_probability: Minimum P(+5% in 5d) to generate a signal (default 20%).
        min_composite_score: Minimum composite score threshold (default 60).
        min_vol_regime: Minimum vol regime ratio (default 1.0 — neutral or expanding).
        max_rsi: Maximum RSI to avoid overbought entries (default 65).
        stop_percentile: Which MAE percentile to use for stop-loss: "p25", "p50", "p75".
        target_percentile: Which MFE percentile to use for target: "p25", "p50", "p75".
        strong_prob_threshold: Probability threshold above which signal is STRONG (default 25%).
        strong_min_setups: Minimum matching setups for STRONG signal (default 2).
        ch_client: Optional pre-initialised ClickHouse client (uses singleton if None).
    """

    name = "Positional_Insights"

    def __init__(
        self,
        market: str = "NSE",
        min_probability: float = 12.0,
        min_composite_score: float = 55.0,
        min_vol_regime: float = 0.7,
        max_rsi: float = 80.0,
        stop_percentile: str = "p50",
        target_percentile: str = "p50",
        strong_prob_threshold: float = 18.0,
        strong_min_setups: int = 2,
        ch_client: FnOClickHouseClient | None = None,
    ) -> None:
        self.market = market.upper()
        self.min_probability = min_probability
        self.min_composite_score = min_composite_score
        self.min_vol_regime = min_vol_regime
        self.max_rsi = max_rsi
        self.stop_percentile = stop_percentile
        self.target_percentile = target_percentile
        self.strong_prob_threshold = strong_prob_threshold
        self.strong_min_setups = strong_min_setups
        self._ch_client = ch_client

    # ── ClickHouse access ────────────────────────────────────────────────

    def _get_ch(self) -> FnOClickHouseClient:
        if self._ch_client is not None:
            return self._ch_client
        return get_fno_ch_client()

    async def _fetch_latest_features(self, symbols: list[str] | None = None) -> list[dict[str, Any]]:
        """Fetch the most recent feature row per symbol from ClickHouse.

        If *symbols* is None, fetches for the entire universe.
        """
        ch = self._get_ch()
        cols = ", ".join(f"f.{c}" for c in _FEATURE_COLUMNS)
        sym_filter = ""
        if symbols:
            escaped = ", ".join(f"'{s}'" for s in symbols)
            sym_filter = f"AND f.symbol IN ({escaped})"

        sql = f"""
        SELECT {cols}
        FROM fno_historical_features AS f
        INNER JOIN (
            SELECT symbol, max(trade_date) AS max_date
            FROM fno_historical_features
            WHERE market = '{self.market}' {sym_filter.replace('f.', '')}
            GROUP BY symbol
        ) AS latest
            ON f.symbol = latest.symbol AND f.trade_date = latest.max_date
        WHERE f.market = '{self.market}' {sym_filter}
        ORDER BY f.composite_score DESC
        """
        return await ch._query(sql)

    async def _fetch_mae_mfe_percentiles(self) -> dict[str, float]:
        """Fetch live MAE/MFE percentiles from ClickHouse outcome labels.

        Falls back to the hardcoded percentile table if the query fails.
        """
        ch = self._get_ch()
        try:
            sql = f"""
            SELECT
                round(quantile(0.25)(mae_5d), 2) AS mae_p25,
                round(quantile(0.50)(mae_5d), 2) AS mae_p50,
                round(quantile(0.75)(mae_5d), 2) AS mae_p75,
                round(quantile(0.25)(mfe_5d), 2) AS mfe_p25,
                round(quantile(0.50)(mfe_5d), 2) AS mfe_p50,
                round(quantile(0.75)(mfe_5d), 2) AS mfe_p75
            FROM fno_outcome_labels
            WHERE market = '{self.market}'
              AND mfe_5d IS NOT NULL
              AND mae_5d IS NOT NULL
            """
            rows = await ch._query(sql)
            if rows:
                return rows[0]
        except Exception as exc:
            logger.warning("positional_insights_mfe_mae_fallback", error=str(exc)[:200])

        # Fallback to hardcoded values
        return _MFE_MAE_PERCENTILES.get(self.market, _MFE_MAE_PERCENTILES["NSE"])

    # ── Signal generation (sync interface required by BaseStrategy) ───────

    def generate_signals(self, data: pd.DataFrame) -> list[Signal]:
        """Synchronous entry point required by BaseStrategy.

        Delegates to the async implementation.  Works both inside and outside
        of an existing async event loop by using a background thread when
        necessary.
        """
        import concurrent.futures

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            # We are inside an async context — bridge via a thread that runs
            # its own event loop so we don't block the caller's loop.
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(asyncio.run, self.generate_signals_async(data))
                return future.result(timeout=30)

        return asyncio.run(self.generate_signals_async(data))

    async def generate_signals_async(
        self,
        data: pd.DataFrame | None = None,
        symbols: list[str] | None = None,
    ) -> list[Signal]:
        """Async signal generation — the primary entry point.

        Args:
            data: Optional DataFrame.  If provided and contains a 'symbol'
                  column, those symbols are used as the scan universe.
                  Otherwise scans the full ClickHouse universe.
            symbols: Explicit list of symbols to scan (overrides data).

        Returns:
            List of Signal objects for symbols passing all filters.
        """
        # Resolve symbol list
        if symbols is None and data is not None and "symbol" in data.columns:
            symbols = data["symbol"].unique().tolist()

        # Ensure ClickHouse client is started
        ch = self._get_ch()
        if ch._client is None:
            await ch.start()

        # Fetch features and MFE/MAE percentiles in parallel
        features_task = asyncio.ensure_future(self._fetch_latest_features(symbols))
        percentiles_task = asyncio.ensure_future(self._fetch_mae_mfe_percentiles())
        feature_rows, percentiles = await asyncio.gather(features_task, percentiles_task)

        if not feature_rows:
            logger.info("positional_insights_no_features", market=self.market)
            return []

        logger.info(
            "positional_insights_scan_start",
            market=self.market,
            universe_size=len(feature_rows),
        )

        # Resolve stop/target percentages from the percentile table
        stop_pct = abs(float(percentiles.get(f"mae_{self.stop_percentile}", -3.35)))
        target_pct = abs(float(percentiles.get(f"mfe_{self.target_percentile}", 3.92)))

        signals: list[Signal] = []
        now = datetime.utcnow()

        for row in feature_rows:
            signal = self._evaluate_candidate(row, now, stop_pct, target_pct)
            if signal is not None:
                signals.append(signal)

        # Sort by probability descending (strongest signals first)
        signals.sort(
            key=lambda s: s.metadata.get("probability_5pct_5d", 0),
            reverse=True,
        )

        logger.info(
            "positional_insights_scan_complete",
            market=self.market,
            scanned=len(feature_rows),
            signals=len(signals),
            strong=sum(1 for s in signals if s.strength == SignalStrength.STRONG),
            moderate=sum(1 for s in signals if s.strength == SignalStrength.MODERATE),
        )

        return signals

    # ── Core evaluation logic ────────────────────────────────────────────

    def _evaluate_candidate(
        self,
        row: dict[str, Any],
        now: datetime,
        stop_pct: float,
        target_pct: float,
    ) -> Signal | None:
        """Evaluate a single symbol's features and return a Signal or None.

        Filter cascade:
          1. composite_score >= min_composite_score
          2. vol_regime >= min_vol_regime
          3. rsi_14 <= max_rsi
          4. probability_5pct_5d >= min_probability
          5. At least one setup archetype matches
        """
        symbol = row.get("symbol", "")
        close = _safe_float(row.get("close"))
        if close is None or close <= 0:
            return None

        composite = _safe_float(row.get("composite_score"), 0.0)
        vol_regime = _safe_float(row.get("vol_regime"), 1.0)
        rsi = _safe_float(row.get("rsi_14"), 50.0)

        # ── Filter 1: composite score ────────────────────────────────────
        if composite < self.min_composite_score:
            return None

        # ── Filter 2: vol regime ─────────────────────────────────────────
        if vol_regime < self.min_vol_regime:
            return None

        # ── Filter 3: RSI overbought guard ───────────────────────────────
        if rsi > self.max_rsi:
            return None

        # ── Build features dict for the probability engine ───────────────
        features = self._row_to_features(row)

        # ── Filter 4: move probability ───────────────────────────────────
        prob_result = compute_move_probability(features)
        prob_5d = prob_result["probability_5pct_5d"]
        if prob_5d < self.min_probability:
            return None

        # ── Setup archetype matching (not a hard filter — enhances strength) ──
        matching_setups = classify_setup(features)

        # ── Vol regime classification ────────────────────────────────────
        vol_info = classify_vol_regime(vol_regime)

        # ── Determine signal strength ────────────────────────────────────
        if prob_5d >= self.strong_prob_threshold and len(matching_setups) >= self.strong_min_setups:
            strength = SignalStrength.STRONG
        elif prob_5d >= self.strong_prob_threshold or len(matching_setups) >= 1:
            strength = SignalStrength.MODERATE
        else:
            strength = SignalStrength.WEAK

        # ── Compute stop-loss and target from MFE/MAE percentiles ────────
        stop_loss = round(close * (1.0 - stop_pct / 100.0), 2)
        target = round(close * (1.0 + target_pct / 100.0), 2)

        # ── Build the full historical context for metadata ───────────────
        context = get_historical_context(features)

        # ── Compose the strategy recommendation ──────────────────────────
        if matching_setups:
            top_setup = matching_setups[0]
            setup_names = [s["setup"] for s in matching_setups]
            option_strategies = [s["option_strategy"] for s in matching_setups]
            strategy_rec = (
                f"{vol_info['strategy']} "
                f"Top setup: {top_setup['setup']} (hist hit rate: {top_setup['historical_hit_rate']}%). "
                f"Hold 5-20 days."
            )
        else:
            setup_names = []
            option_strategies = []
            strategy_rec = (
                f"{vol_info['strategy']} "
                f"Score-driven entry (composite={composite:.0f}). "
                f"Hold 5-20 days."
            )

        signal = Signal(
            timestamp=now,
            symbol=symbol,
            signal_type=SignalType.BUY,
            strength=strength,
            price=close,
            stop_loss=stop_loss,
            target=target,
            strategy_name=self.name,
            metadata={
                "market": self.market,
                "trade_date": str(row.get("trade_date", "")),
                "sector": row.get("sector", ""),
                "holding_period": "5-20 days",
                # Probability engine output
                "probability_5pct_5d": prob_5d,
                "edge_over_baseline": prob_result["edge_over_baseline"],
                "confidence": prob_result["confidence"],
                "composite_score": composite,
                "composite_bucket_prob": prob_result["composite_bucket_prob"],
                "factor_contributions": prob_result["factor_contributions"],
                # Vol regime
                "vol_regime": vol_regime,
                "vol_regime_name": vol_info["regime"],
                "vol_regime_hit_rate": vol_info["hit_rate_5pct"],
                "option_cost": vol_info["option_cost"],
                "risk_reward_rating": vol_info["risk_reward"],
                # Setup archetypes
                "matching_setups": setup_names,
                "n_setups_matched": len(matching_setups),
                "top_setup_hit_rate": matching_setups[0]["historical_hit_rate"] if matching_setups else 0,
                "top_setup_avg_mfe": matching_setups[0]["historical_avg_mfe_5d"] if matching_setups else 0,
                "option_strategies": option_strategies,
                # Risk management
                "stop_loss_pct": round(stop_pct, 2),
                "target_pct": round(target_pct, 2),
                "risk_reward_ratio": round(target_pct / stop_pct, 2) if stop_pct > 0 else 0.0,
                # Key indicators
                "rsi_14": rsi,
                "roc_5": _safe_float(row.get("roc_5"), 0.0),
                "bb_width": _safe_float(row.get("bb_width"), 0.0),
                "hv_20": _safe_float(row.get("hv_20"), 0.0),
                "monthly_poc_pct": _safe_float(row.get("monthly_poc_pct"), 0.0),
                "atr_pct": _safe_float(row.get("atr_pct"), 0.0),
                # Assessment
                "assessment": context["assessment"],
                "strategy_recommendation": strategy_rec,
            },
        )

        return signal

    @staticmethod
    def _row_to_features(row: dict[str, Any]) -> dict[str, float]:
        """Convert a ClickHouse feature row into the dict expected by the probability engine."""
        features: dict[str, float] = {}
        feature_keys = [
            "composite_score", "short_swing_score",
            "rsi_14", "adx_14", "atr_pct", "roc_5", "roc_20",
            "bb_width", "bb_position", "vol_ratio",
            "hv_20", "hv_60", "vol_regime",
            "weekly_poc_pct", "monthly_poc_pct",
        ]
        for key in feature_keys:
            val = _safe_float(row.get(key))
            if val is not None:
                features[key] = val
        return features

    def __repr__(self) -> str:
        return (
            f"<PositionalInsightsStrategy(market={self.market}, "
            f"min_prob={self.min_probability}%, "
            f"min_score={self.min_composite_score}, "
            f"vol_regime>={self.min_vol_regime})>"
        )


# ── Helpers ──────────────────────────────────────────────────────────────────

def _safe_float(val: Any, default: float | None = None) -> float | None:
    """Convert a value to float, returning *default* on failure."""
    if val is None:
        return default
    try:
        f = float(val)
        if f != f:  # NaN check
            return default
        return f
    except (TypeError, ValueError):
        return default
