"""FnO Research ranking engine.

Computes the 100-point composite score and the two directional lane scores
for every symbol in the 209-stock FnO universe.

Score breakdown (base weights, same for composite):
  sector_regime_score                  20
  stock_vs_sector_rs_score             15
  monthly_profile_score                20
  weekly_profile_score                 15
  trend_expansion_score                15
  volatility_compression_release_score 10
  liquidity_score                       5
  ─────────────────────────────────────
  Total                               100

Lane-specific re-weights:
  short_swing_30m  → heavier weekly_profile (25) + trend_expansion (25)
  swing_hourly     → heavier monthly_profile (25) + sector_regime (25)

A symbol is actionable in a lane only when:
  lane_score >= 70  AND  lane_score - opposite_lane_score >= 10
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Weight tables ─────────────────────────────────────────────────────────────

# Base 100-point composite weights (same for both directions at composite level)
BASE_WEIGHTS: dict[str, float] = {
    "sector_regime_score":                   20,
    "stock_vs_sector_rs_score":              15,
    "monthly_profile_score":                 20,
    "weekly_profile_score":                  15,
    "trend_expansion_score":                 15,
    "volatility_compression_release_score":  10,
    "liquidity_score":                        5,
}

# short_swing_30m lane weights (heavier weekly profile + recent expansion)
SHORT_SWING_WEIGHTS: dict[str, float] = {
    "sector_regime_score":                   15,
    "stock_vs_sector_rs_score":              15,
    "monthly_profile_score":                 10,
    "weekly_profile_score":                  25,
    "trend_expansion_score":                 25,
    "volatility_compression_release_score":   5,
    "liquidity_score":                        5,
}

# swing_hourly lane weights (heavier monthly profile + sector persistence)
SWING_HOURLY_WEIGHTS: dict[str, float] = {
    "sector_regime_score":                   25,
    "stock_vs_sector_rs_score":              15,
    "monthly_profile_score":                 25,
    "weekly_profile_score":                  10,
    "trend_expansion_score":                 10,
    "volatility_compression_release_score":  10,
    "liquidity_score":                        5,
}

ACTIONABLE_THRESHOLD = 70.0    # lane score must be >= 70
ACTIONABLE_MARGIN   =  10.0    # must exceed opposite lane by >= 10


@dataclass
class FactorScores:
    """Raw factor scores, each normalised to 0-100 before weighting."""
    sector_regime_score: float = 50.0                   # 0-100 (maps to 0-20 points)
    stock_vs_sector_rs_score: float = 50.0              # 0-100 percentile
    monthly_profile_score: float = 50.0                 # 0-100
    weekly_profile_score: float = 50.0                  # 0-100
    trend_expansion_score: float = 50.0                 # 0-100
    volatility_compression_release_score: float = 50.0  # 0-100
    liquidity_score: float = 50.0                       # 0-100


@dataclass
class SymbolScore:
    symbol: str
    sector: str
    direction: str                   # bullish / bearish / neutral
    factors: FactorScores = field(default_factory=FactorScores)
    composite_score: float = 0.0     # 0-100 weighted by BASE_WEIGHTS
    short_swing_score: float = 0.0   # 0-100 weighted by SHORT_SWING_WEIGHTS
    swing_hourly_score: float = 0.0  # 0-100 weighted by SWING_HOURLY_WEIGHTS
    short_swing_actionable: bool = False
    swing_hourly_actionable: bool = False
    ltp: float = 0.0
    atr_pct: float = 0.0
    weekly_vah: float | None = None
    weekly_val: float | None = None
    weekly_poc: float | None = None
    monthly_vah: float | None = None
    monthly_val: float | None = None
    monthly_poc: float | None = None


def _weighted_score(factors: FactorScores, weights: dict[str, float]) -> float:
    """Compute weighted score scaled to 0-100.

    Each factor is in 0-100 range.  We multiply factor × (weight/100) and sum.
    """
    total = 0.0
    for key, w in weights.items():
        val = getattr(factors, key, 50.0)
        total += val * (w / 100.0)
    return round(total, 2)


def _check_actionable(
    lane_score: float,
    opposite_score: float,
) -> bool:
    return lane_score >= ACTIONABLE_THRESHOLD and (lane_score - opposite_score) >= ACTIONABLE_MARGIN


# ── Indicator helpers (pure functions, no external deps) ──────────────────────

def _atr(candles: list[list[Any]], n: int = 14) -> float:
    """Average True Range over last n candles. candle format [t,o,h,l,c,v]."""
    if len(candles) < n + 1:
        return 0.0
    trs = []
    for i in range(1, len(candles)):
        h, lo, pc = float(candles[i][2]), float(candles[i][3]), float(candles[i-1][4])
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    if len(trs) < n:
        return 0.0
    return sum(trs[-n:]) / n


def _sma(values: list[float], n: int) -> float | None:
    if len(values) < n:
        return None
    return sum(values[-n:]) / n


def _ema(values: list[float], n: int) -> float | None:
    if len(values) < n:
        return None
    k = 2.0 / (n + 1)
    ema = sum(values[:n]) / n
    for v in values[n:]:
        ema = v * k + ema * (1 - k)
    return ema


def _adx(candles: list[list[Any]], n: int = 14) -> float:
    """Approximate ADX from daily OHLCV candles."""
    if len(candles) < n * 2 + 1:
        return 20.0
    plus_dm_list, minus_dm_list, tr_list = [], [], []
    for i in range(1, len(candles)):
        h, l = float(candles[i][2]), float(candles[i][3])
        ph, pl = float(candles[i-1][2]), float(candles[i-1][3])
        pc = float(candles[i-1][4])
        up_move = h - ph
        down_move = pl - l
        plus_dm_list.append(up_move if up_move > down_move and up_move > 0 else 0)
        minus_dm_list.append(down_move if down_move > up_move and down_move > 0 else 0)
        tr_list.append(max(h - l, abs(h - pc), abs(l - pc)))
    if len(tr_list) < n:
        return 20.0
    smoothed_tr = sum(tr_list[:n])
    smoothed_plus = sum(plus_dm_list[:n])
    smoothed_minus = sum(minus_dm_list[:n])
    dx_list = []
    for i in range(n, len(tr_list)):
        smoothed_tr = smoothed_tr - smoothed_tr / n + tr_list[i]
        smoothed_plus = smoothed_plus - smoothed_plus / n + plus_dm_list[i]
        smoothed_minus = smoothed_minus - smoothed_minus / n + minus_dm_list[i]
        if smoothed_tr == 0:
            continue
        di_plus = 100 * smoothed_plus / smoothed_tr
        di_minus = 100 * smoothed_minus / smoothed_tr
        denom = di_plus + di_minus
        if denom == 0:
            continue
        dx_list.append(100 * abs(di_plus - di_minus) / denom)
    if not dx_list:
        return 20.0
    return sum(dx_list[-n:]) / min(len(dx_list), n)


def _bollinger_width(closes: list[float], n: int = 20) -> list[float]:
    """Return per-bar BB width (upper - lower) / middle * 100."""
    widths = []
    for i in range(n - 1, len(closes)):
        window = closes[i - n + 1:i + 1]
        mean = sum(window) / n
        std = (_std_list(window)) or 0.001
        widths.append(2 * 2 * std / mean * 100)  # 2σ width
    return widths


def _std_list(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return (sum((v - mean) ** 2 for v in values) / len(values)) ** 0.5


def _profile_levels(
    candles: list[list[Any]],
    n_bars: int,
) -> tuple[float | None, float | None, float | None]:
    """Approximate POC, VAH, VAL from last n_bars daily candles.

    Uses volume-at-price proxy: assign each bar's volume to its typical price.
    VAH/VAL = value area spanning 70% of total volume.
    POC = bar with highest volume.
    """
    if len(candles) < n_bars:
        n_bars = len(candles)
    if n_bars < 2:
        return None, None, None

    recent = candles[-n_bars:]
    # Build price → volume map via 1-tick-wide buckets (approximation)
    volume_map: dict[float, float] = {}
    for c in recent:
        h, lo, vol = float(c[2]), float(c[3]), float(c[5])
        typical = (float(c[2]) + float(c[3]) + float(c[4])) / 3
        # Assign volume to typical price (simplified; intraday data not available)
        volume_map[round(typical, 2)] = volume_map.get(round(typical, 2), 0) + vol

    if not volume_map:
        return None, None, None

    sorted_prices = sorted(volume_map.keys())
    total_vol = sum(volume_map.values())
    poc = max(volume_map, key=lambda p: volume_map[p])

    # Value area: start at POC and expand until 70% covered
    target = 0.7 * total_vol
    va_vol = volume_map[poc]
    poc_idx = sorted_prices.index(poc)
    lo_idx, hi_idx = poc_idx, poc_idx
    while va_vol < target:
        expand_up = sorted_prices[hi_idx + 1] if hi_idx + 1 < len(sorted_prices) else None
        expand_dn = sorted_prices[lo_idx - 1] if lo_idx - 1 >= 0 else None
        if expand_up is None and expand_dn is None:
            break
        up_vol = volume_map.get(expand_up, 0) if expand_up else 0
        dn_vol = volume_map.get(expand_dn, 0) if expand_dn else 0
        if up_vol >= dn_vol and expand_up is not None:
            hi_idx += 1
            va_vol += up_vol
        elif expand_dn is not None:
            lo_idx -= 1
            va_vol += dn_vol
        else:
            break

    return poc, sorted_prices[hi_idx], sorted_prices[lo_idx]


def compute_factor_scores(
    symbol: str,
    candles: list[list[Any]],         # daily OHLCV [t,o,h,l,c,v] oldest first
    sector_regime_score_raw: float,    # 0-20 from sector engine (already scaled)
    stock_rs_percentile: float,        # 0-1 percentile
) -> FactorScores:
    """Compute all 7 factors for one symbol.

    Args:
        symbol: FnO symbol name.
        candles: Daily OHLCV candles (oldest first), minimum 60 needed.
        sector_regime_score_raw: 0-20 score from sector_engine.
        stock_rs_percentile: 0-1 percentile of stock RS vs sector peers.

    Returns:
        FactorScores with each factor normalised to 0-100.
    """
    closes = [float(c[4]) for c in candles]
    n = len(closes)

    # 1. Sector regime score — map 0-20 to 0-100
    sec_score = (sector_regime_score_raw / 20.0) * 100

    # 2. Stock vs sector RS score — percentile 0-1 → 0-100
    rs_score = stock_rs_percentile * 100

    # 3. Monthly profile score (last ~20 trading days)
    poc_m, vah_m, val_m = _profile_levels(candles, 20)
    if poc_m and vah_m and val_m and n > 0:
        price = closes[-1]
        range_m = vah_m - val_m or 1.0
        if price >= vah_m:
            monthly_score = 90.0
        elif price >= poc_m:
            monthly_score = 60.0 + 30.0 * (price - poc_m) / (vah_m - poc_m + 0.001)
        elif price >= val_m:
            monthly_score = 30.0 + 30.0 * (price - val_m) / (poc_m - val_m + 0.001)
        else:
            monthly_score = max(0, 30.0 - 30.0 * (val_m - price) / (range_m + 0.001))
    else:
        monthly_score = 50.0

    # 4. Weekly profile score (last ~5 trading days)
    poc_w, vah_w, val_w = _profile_levels(candles, 5)
    if poc_w and vah_w and val_w and n > 0:
        price = closes[-1]
        if price >= vah_w:
            weekly_score = 90.0
        elif price >= poc_w:
            weekly_score = 60.0 + 30.0 * (price - poc_w) / (vah_w - poc_w + 0.001)
        elif price >= val_w:
            weekly_score = 30.0 + 30.0 * (price - val_w) / (poc_w - val_w + 0.001)
        else:
            weekly_score = max(0, 30.0 - 30.0 * (val_w - price) / ((vah_w - val_w) + 0.001))
    else:
        weekly_score = 50.0

    # 5. Trend expansion score = ADX + ATR expansion
    adx = _adx(candles, 14)
    if adx >= 30:
        adx_score = 100.0
    elif adx >= 25:
        adx_score = 75.0
    elif adx >= 20:
        adx_score = 50.0
    else:
        adx_score = 25.0

    atr_now = _atr(candles[-15:], 5) if len(candles) >= 15 else 0
    atr_prev = _atr(candles[-30:-15], 5) if len(candles) >= 30 else atr_now
    atr_expansion = (atr_now / atr_prev) if atr_prev > 0 else 1.0
    if atr_expansion >= 1.5:
        exp_score = 100.0
    elif atr_expansion >= 1.2:
        exp_score = 75.0
    elif atr_expansion >= 1.0:
        exp_score = 50.0
    else:
        exp_score = 25.0

    trend_score = (adx_score * 0.5 + exp_score * 0.5)

    # 6. Volatility compression-release score
    bw = _bollinger_width(closes, 20)
    if len(bw) >= 10:
        min_bw = min(bw[-10:])
        recent_bw = bw[-1]
        if min_bw > 0 and recent_bw / min_bw >= 1.3:
            vol_cr_score = 90.0   # release confirmed
        elif min_bw > 0 and recent_bw / min_bw <= 0.7:
            vol_cr_score = 70.0   # compression in progress (setup)
        else:
            vol_cr_score = 40.0
    else:
        vol_cr_score = 50.0

    # 7. Liquidity score — volume vs 20-day average
    volumes = [float(c[5]) for c in candles[-21:] if float(c[5]) > 0]
    if len(volumes) >= 2:
        avg_vol = sum(volumes[:-1]) / len(volumes[:-1])
        today_vol = volumes[-1]
        ratio = today_vol / avg_vol if avg_vol > 0 else 1.0
        if ratio >= 2.0:
            liq_score = 100.0
        elif ratio >= 1.5:
            liq_score = 80.0
        elif ratio >= 1.0:
            liq_score = 60.0
        else:
            liq_score = 30.0
    else:
        liq_score = 50.0

    return FactorScores(
        sector_regime_score=round(sec_score, 2),
        stock_vs_sector_rs_score=round(rs_score, 2),
        monthly_profile_score=round(monthly_score, 2),
        weekly_profile_score=round(weekly_score, 2),
        trend_expansion_score=round(trend_score, 2),
        volatility_compression_release_score=round(vol_cr_score, 2),
        liquidity_score=round(liq_score, 2),
    )


def build_symbol_score(
    symbol: str,
    sector: str,
    candles: list[list[Any]],
    sector_regime_long: float,   # 0-20
    sector_regime_short: float,  # 0-20
    stock_rs_pct_long: float,    # 0-1 (long = outperforming sector)
) -> SymbolScore:
    """Build a complete SymbolScore for one symbol.

    The direction is determined by which composite score dominates.
    """
    if not candles or len(candles) < 10:
        return SymbolScore(symbol=symbol, sector=sector, direction="neutral")

    closes = [float(c[4]) for c in candles]
    ltp = closes[-1]
    atr = _atr(candles, 14)
    atr_pct = round((atr / ltp * 100) if ltp > 0 else 0, 2)

    # Long factors
    factors_long = compute_factor_scores(
        symbol, candles, sector_regime_long, stock_rs_pct_long
    )

    # Short factors — invert profile scores and use short-side sector score
    stock_rs_pct_short = 1.0 - stock_rs_pct_long
    factors_short = compute_factor_scores(
        symbol, candles, sector_regime_short, stock_rs_pct_short
    )
    # Mirror profile scores for short
    factors_short.monthly_profile_score = 100 - factors_long.monthly_profile_score
    factors_short.weekly_profile_score = 100 - factors_long.weekly_profile_score

    # Composite scores
    long_composite = _weighted_score(factors_long, BASE_WEIGHTS)
    short_composite = _weighted_score(factors_short, BASE_WEIGHTS)

    # Choose dominant direction
    if long_composite >= short_composite:
        direction = "bullish"
        factors = factors_long
        composite = long_composite
    else:
        direction = "bearish"
        factors = factors_short
        composite = short_composite

    # Lane scores (directional, using winning direction's factors)
    short_swing_score = _weighted_score(factors, SHORT_SWING_WEIGHTS)
    swing_hourly_score = _weighted_score(factors, SWING_HOURLY_WEIGHTS)

    # Actionability
    ss_actionable = _check_actionable(short_swing_score, swing_hourly_score)
    sh_actionable = _check_actionable(swing_hourly_score, short_swing_score)

    # Profile levels for the snapshot
    poc_m, vah_m, val_m = _profile_levels(candles, 20)
    poc_w, vah_w, val_w = _profile_levels(candles, 5)

    return SymbolScore(
        symbol=symbol,
        sector=sector,
        direction=direction,
        factors=factors,
        composite_score=round(composite, 2),
        short_swing_score=round(short_swing_score, 2),
        swing_hourly_score=round(swing_hourly_score, 2),
        short_swing_actionable=ss_actionable,
        swing_hourly_actionable=sh_actionable,
        ltp=round(ltp, 2),
        atr_pct=atr_pct,
        weekly_vah=vah_w,
        weekly_val=val_w,
        weekly_poc=poc_w,
        monthly_vah=vah_m,
        monthly_val=val_m,
        monthly_poc=poc_m,
    )
