"""Sector engine for FnO Research.

Builds equal-weight sector baskets from fno_constants.SECTORS, computes
RRG state (Leading / Weakening / Lagging / Improving) for each sector
relative to NSE:NIFTY50-INDEX, and returns per-sector regime scores on
a 0-20 scale aligned with the 100-point ranking model.

Sector eligibility for long candidates: Leading or Improving  (score 16-20)
Sector eligibility for short candidates: Lagging or Weakening (score 0-8)
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.config.fno_constants import SECTORS
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Quadrant → regime score mapping ──────────────────────────────────────────
# These scores are used in the long-direction ranking.  For shorts, the caller
# should use (20 - regime_score) so that Lagging sectors get max credit.
QUADRANT_LONG_SCORE: dict[str, float] = {
    "Leading":   20.0,
    "Improving": 16.0,
    "Weakening":  8.0,
    "Lagging":    0.0,
}

QUADRANT_SHORT_SCORE: dict[str, float] = {
    "Lagging":   20.0,
    "Weakening": 16.0,
    "Improving":  8.0,
    "Leading":    0.0,
}

# Long candidates allowed from these quadrants; short from the others
LONG_ALLOWED_QUADRANTS = {"Leading", "Improving"}
SHORT_ALLOWED_QUADRANTS = {"Lagging", "Weakening"}


@dataclass
class SectorState:
    sector: str
    rrg_quadrant: str          # Leading / Weakening / Lagging / Improving
    rs_ratio: float
    rs_momentum: float
    regime_score_long: float   # 0-20 for long
    regime_score_short: float  # 0-20 for short
    symbol_count: int
    basket_return_1d: float    # equal-weight 1-day return
    basket_return_5d: float    # equal-weight 5-day return


def _ema(values: list[float], period: int) -> list[float]:
    if not values or period < 1:
        return values
    k = 2.0 / (period + 1)
    result = [values[0]]
    for v in values[1:]:
        result.append(v * k + result[-1] * (1 - k))
    return result


def _std(values: list[float]) -> float:
    if len(values) < 2:
        return 1.0
    mean = sum(values) / len(values)
    variance = sum((v - mean) ** 2 for v in values) / len(values)
    return variance ** 0.5 or 1.0


def _classify_quadrant(rs_ratio: float, rs_momentum: float) -> str:
    if rs_ratio >= 100 and rs_momentum >= 100:
        return "Leading"
    if rs_ratio >= 100 and rs_momentum < 100:
        return "Weakening"
    if rs_ratio < 100 and rs_momentum >= 100:
        return "Improving"
    return "Lagging"


def compute_sector_states(
    symbol_closes: dict[str, list[float]],  # symbol → list of daily closes (oldest first)
    benchmark_closes: list[float],           # NIFTY50 daily closes (oldest first)
    lookback: int = 14,
    smoothing: int = 5,
) -> dict[str, SectorState]:
    """Compute RRG state for every sector basket.

    Args:
        symbol_closes: Map of equity symbol → daily close series.
        benchmark_closes: NIFTY50 daily close series (same length).
        lookback: RS normalisation lookback.
        smoothing: EMA smoothing period.

    Returns:
        Dict mapping sector name → SectorState.
    """
    min_len = lookback + smoothing + 5
    if len(benchmark_closes) < min_len:
        logger.warning("sector_rrg_insufficient_benchmark", required=min_len, got=len(benchmark_closes))
        return {}

    bench = benchmark_closes

    results: dict[str, SectorState] = {}

    for sector, members in SECTORS.items():
        # Filter members that have data
        valid: list[list[float]] = []
        for sym in members:
            closes = symbol_closes.get(sym)
            if closes and len(closes) >= min_len:
                # Align length to benchmark
                n = min(len(closes), len(bench))
                valid.append(closes[-n:])

        if not valid:
            continue

        n = min(len(s) for s in valid)
        n = min(n, len(bench))
        # Equal-weight basket: average close at each bar
        basket: list[float] = [
            sum(s[-n + i] for s in valid) / len(valid)
            for i in range(n)
        ]
        bench_aligned = bench[-n:]

        # RS line = basket / benchmark * 100
        rs_line = [
            (basket[i] / bench_aligned[i]) * 100
            if bench_aligned[i] > 0 else 100.0
            for i in range(n)
        ]

        # EMA smoothed RS-Ratio
        rs_ratio_raw = _ema(rs_line, smoothing)

        # Normalise around 100
        tail = rs_ratio_raw[-lookback:]
        mean_r = sum(tail) / len(tail)
        std_r = _std(tail)
        rs_ratio_norm = [100 + (v - mean_r) / std_r * 10 for v in rs_ratio_raw]

        # RS-Momentum = rate of change of normalised RS-Ratio
        rs_momentum: list[float] = [100.0]
        for i in range(1, len(rs_ratio_norm)):
            prev = rs_ratio_norm[i - 1]
            roc = ((rs_ratio_norm[i] - prev) / abs(prev) * 1000) if prev != 0 else 0
            rs_momentum.append(100 + roc)

        cur_ratio = rs_ratio_norm[-1]
        cur_mom = rs_momentum[-1]
        quadrant = _classify_quadrant(cur_ratio, cur_mom)

        # 1-day and 5-day basket returns
        ret_1d = (basket[-1] / basket[-2] - 1) * 100 if len(basket) >= 2 else 0.0
        ret_5d = (basket[-1] / basket[-6] - 1) * 100 if len(basket) >= 6 else ret_1d

        results[sector] = SectorState(
            sector=sector,
            rrg_quadrant=quadrant,
            rs_ratio=round(cur_ratio, 2),
            rs_momentum=round(cur_mom, 2),
            regime_score_long=QUADRANT_LONG_SCORE[quadrant],
            regime_score_short=QUADRANT_SHORT_SCORE[quadrant],
            symbol_count=len(valid),
            basket_return_1d=round(ret_1d, 3),
            basket_return_5d=round(ret_5d, 3),
        )

    return results


def compute_stock_vs_sector_rs(
    symbol: str,
    symbol_closes: list[float],
    sector_closes: list[float],   # equal-weight basket closes
    lookback: int = 14,
) -> float:
    """Return stock RS percentile score (0-15) vs its sector basket.

    Computes trailing `lookback`-day RS and normalises against all peers
    in the sector.  This function returns a raw RS ratio value; the caller
    is responsible for ranking across peers and mapping to the 0-15 scale.
    """
    n = min(len(symbol_closes), len(sector_closes))
    if n < lookback + 1:
        return 7.5  # neutral fallback

    s = symbol_closes[-n:]
    b = sector_closes[-n:]

    # RS line over lookback: recent relative performance
    rs_values: list[float] = []
    for i in range(lookback, n):
        if b[i] > 0 and b[i - lookback] > 0:
            stock_ret = (s[i] / s[i - lookback]) if s[i - lookback] > 0 else 1
            sector_ret = (b[i] / b[i - lookback])
            rs_values.append(stock_ret / sector_ret)

    if not rs_values:
        return 7.5

    # Return the most recent RS ratio (caller ranks across universe)
    return rs_values[-1]


def rs_ratio_to_score(rs_ratio: float, all_ratios: list[float]) -> float:
    """Map a raw RS ratio to 0-15 score via percentile rank.

    Args:
        rs_ratio: RS ratio for one symbol.
        all_ratios: All RS ratios in the same sector.

    Returns:
        Score in [0, 15].
    """
    if not all_ratios:
        return 7.5
    rank = sum(1 for r in all_ratios if r <= rs_ratio) / len(all_ratios)
    return round(rank * 15, 2)
