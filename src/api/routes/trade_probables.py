"""Trade Probables — Weekly (>3-5%) and Monthly (>10%) swing-trade scanner.

Uses historical daily OHLCV data from Fyers to rank Nifty 50 stocks by their
probability of making a significant directional move within the next week or
month. Pure price-action / indicator scoring — no ML required.

Scoring factors (each contributes positively or negatively):
  - Rate of Change (momentum direction)
  - RSI state (trending vs overbought/oversold)
  - Price vs SMA-20 / EMA-10 (trend bias)
  - Closing streak (consecutive up/down days)
  - ATR-expected move vs threshold (volatility eligibility)

Weekly threshold  : ATR(14) × 5 trading days ≥ 3 %
Monthly threshold : ATR(14) × 20 trading days ≥ 8 %
"""

from __future__ import annotations

import asyncio
from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Query

from src.api.dependencies import get_fyers_client
from src.config.agent_universe import NIFTY50_WATCHLIST_SYMBOLS
from src.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/trade-probables", tags=["trade-probables"])

_SYMBOLS: list[str] = list(NIFTY50_WATCHLIST_SYMBOLS)
_CONCURRENCY = 8  # parallel Fyers history calls


# ─── Display helper ────────────────────────────────────────────────────────────

def _display(symbol: str) -> str:
    s = symbol.split(":")[-1] if ":" in symbol else symbol
    return s.replace("-EQ", "").replace("-INDEX", "")


# ─── Indicator calculations ───────────────────────────────────────────────────

def _sma(data: list[float], n: int) -> float | None:
    if len(data) < n:
        return None
    return sum(data[-n:]) / n


def _ema(data: list[float], n: int) -> float | None:
    if len(data) < n:
        return None
    k = 2.0 / (n + 1)
    ema = sum(data[:n]) / n           # seed with simple average
    for v in data[n:]:
        ema = v * k + ema * (1 - k)
    return ema


def _atr(candles: list[list], n: int = 14) -> float | None:
    """Average True Range over last n candles (uses full candle list for smoothing)."""
    if len(candles) < n + 1:
        return None
    trs: list[float] = []
    for i in range(1, len(candles)):
        h = float(candles[i][2])
        lo = float(candles[i][3])
        pc = float(candles[i - 1][4])
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    if len(trs) < n:
        return None
    return sum(trs[-n:]) / n


def _rsi(closes: list[float], n: int = 14) -> float | None:
    if len(closes) < n + 1:
        return None
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    avg_gain = sum(gains[-n:]) / n
    avg_loss = sum(losses[-n:]) / n
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return round(100 - 100 / (1 + rs), 1)


def _roc(closes: list[float], n: int) -> float | None:
    """Rate of Change (%) over n periods."""
    if len(closes) < n + 1:
        return None
    base = closes[-(n + 1)]
    if base == 0:
        return None
    return round((closes[-1] - base) / base * 100, 2)


# ─── Per-symbol analysis ──────────────────────────────────────────────────────

def _analyse(symbol: str, candles: list[list], horizon: str) -> dict[str, Any] | None:
    """Score a symbol and return a probable dict, or None if below threshold."""
    if not candles or len(candles) < 22:
        return None

    closes = [float(c[4]) for c in candles]
    ltp = closes[-1]
    if ltp <= 0:
        return None

    # 52-week context (use all available candles ≤ 252 days)
    look = candles[-252:]
    high52 = max(float(c[2]) for c in look)
    low52  = min(float(c[3]) for c in look)
    pct_from_high = round((ltp - high52) / high52 * 100, 2)
    pct_from_low  = round((ltp - low52)  / low52  * 100, 2)

    if horizon == "weekly":
        roc_periods, move_periods, min_move_pct = 5, 5, 3.0
    else:  # monthly
        roc_periods, move_periods, min_move_pct = 20, 20, 8.0

    atr = _atr(candles, 14)
    if not atr:
        return None

    rsi   = _rsi(closes, 14)
    roc   = _roc(closes, roc_periods)
    sma20 = _sma(closes, 20)
    ema10 = _ema(closes, 10)

    expected_move_pct = round(atr * move_periods / ltp * 100, 2)
    if expected_move_pct < min_move_pct:
        return None

    # ── Direction scoring ──────────────────────────────────────────────────
    bull = 0
    bear = 0

    if roc is None:
        return None
    if roc > 0:
        bull += 2
    else:
        bear += 2

    if rsi is not None:
        if 50 < rsi < 72:
            bull += 2
        elif 28 < rsi < 50:
            bear += 2
        elif rsi >= 72:
            bull += 1          # overbought — partial
        elif rsi <= 28:
            bear += 1

    if sma20 is not None:
        if ltp > sma20:
            bull += 1
        else:
            bear += 1

    if ema10 is not None:
        if ltp > ema10:
            bull += 1
        else:
            bear += 1

    # Closing-streak bonus
    streak_up = 0
    streak_dn = 0
    for i in range(len(closes) - 1, max(len(closes) - 6, 0), -1):
        if closes[i] > closes[i - 1]:
            streak_up += 1
        else:
            break
    for i in range(len(closes) - 1, max(len(closes) - 6, 0), -1):
        if closes[i] < closes[i - 1]:
            streak_dn += 1
        else:
            break
    if streak_up >= 3:
        bull += 1
    if streak_dn >= 3:
        bear += 1

    direction = "bullish" if bull >= bear else "bearish"

    # ── Probability score 0–95 ─────────────────────────────────────────────
    total = bull + bear
    dominant = max(bull, bear)
    signal_strength = (dominant / total * 100) if total > 0 else 50.0

    # Bonus for moves well above the threshold
    if horizon == "weekly":
        move_bonus = min(20.0, (expected_move_pct - min_move_pct) * 4)
    else:
        move_bonus = min(20.0, (expected_move_pct - min_move_pct) * 2)

    # Penalty when RSI is extreme (overbought/oversold chasing)
    rsi_penalty = 0.0
    if rsi is not None:
        if direction == "bullish" and rsi > 78:
            rsi_penalty = 8.0
        elif direction == "bearish" and rsi < 22:
            rsi_penalty = 8.0

    probability = min(95, int(round(signal_strength * 0.80 + move_bonus - rsi_penalty)))

    # ── Target / stop via ATR ──────────────────────────────────────────────
    if direction == "bullish":
        target   = round(ltp + atr * move_periods * 0.70, 2)
        stop_val = round(ltp - atr * 1.5, 2)
    else:
        target   = round(ltp - atr * move_periods * 0.70, 2)
        stop_val = round(ltp + atr * 1.5, 2)

    target_pct = round((target - ltp) / ltp * 100, 2)
    stop_pct   = round((stop_val - ltp) / ltp * 100, 2)
    rr = round(abs(target_pct) / abs(stop_pct), 2) if stop_pct and abs(stop_pct) > 0.01 else None

    # ── Setup label ────────────────────────────────────────────────────────
    if horizon == "weekly":
        if roc and abs(roc) > 4 and direction == "bullish":
            setup = "Momentum Continuation"
        elif roc and abs(roc) > 4 and direction == "bearish":
            setup = "Momentum Reversal"
        elif pct_from_high > -3 and direction == "bullish":
            setup = "52W High Breakout"
        elif pct_from_low < 10 and direction == "bearish":
            setup = "Near Support Breakdown"
        else:
            setup = "Trend Follow"
    else:
        if roc and abs(roc) > 10 and direction == "bullish":
            setup = "Strong Monthly Momentum"
        elif roc and abs(roc) > 10 and direction == "bearish":
            setup = "Monthly Downtrend"
        elif pct_from_high > -5:
            setup = "52W High Breakout Attempt"
        elif pct_from_low < 15 and direction == "bullish":
            setup = "Monthly Base Reversal"
        else:
            setup = "Swing Trend Play"

    return {
        "symbol": symbol,
        "display_name": _display(symbol),
        "ltp": ltp,
        "direction": direction,
        "probability": probability,
        "expected_move_pct": expected_move_pct,
        "target": target,
        "target_pct": target_pct,
        "stop": stop_val,
        "stop_pct": stop_pct,
        "rr": rr,
        "rsi": rsi,
        "roc": roc,
        "atr": round(atr, 2),
        "atr_pct": round(atr / ltp * 100, 2),
        "setup": setup,
        "pct_from_high": pct_from_high,
        "pct_from_low": pct_from_low,
        "high_52w": round(high52, 2),
        "low_52w": round(low52, 2),
        "candle_count": len(candles),
    }


# ─── Fyers data fetch ──────────────────────────────────────────────────────────

async def _fetch_candles(fyers, symbol: str, days_back: int) -> list[list]:
    today = date.today()
    range_from = (today - timedelta(days=days_back)).strftime("%Y-%m-%d")
    range_to   = today.strftime("%Y-%m-%d")
    try:
        resp = await asyncio.to_thread(
            fyers.get_history,
            symbol, "D", range_from, range_to, 0, 1,
        )
        return resp.get("candles", [])
    except Exception as exc:
        logger.debug("trade_probables_fetch_failed", symbol=symbol, error=str(exc))
        return []


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/scan")
async def scan_trade_probables(
    horizon: str = Query(
        "weekly",
        description="weekly = 3-5% in ~5 days  |  monthly = 10% in ~20 days",
    ),
    min_probability: int = Query(50, ge=0, le=100, description="Minimum probability score"),
    direction: str = Query("all", description="all | bullish | bearish"),
    max_symbols: int = Query(50, ge=1, le=50, description="Cap on symbols processed"),
) -> dict[str, Any]:
    """Scan Nifty 50 for swing-trade setups.

    Weekly: looks for stocks likely to move >3-5% in the next 5 trading days.
    Monthly: looks for stocks likely to move >10% in the next 20 trading days.
    Returns a probability-ranked list with ATR-based targets and stops.
    """
    fyers = get_fyers_client()
    if not fyers.is_authenticated:
        return {
            "results": [],
            "horizon": horizon,
            "total": 0,
            "note": "Not authenticated with Fyers — login to enable Trade Probables scanner",
        }

    days_back = 100 if horizon == "weekly" else 300   # need enough history for indicators
    symbols = _SYMBOLS[:max_symbols]

    sem = asyncio.Semaphore(_CONCURRENCY)

    async def _bounded(sym: str) -> dict[str, Any] | None:
        async with sem:
            candles = await _fetch_candles(fyers, sym, days_back)
            return _analyse(sym, candles, horizon)

    tasks = [_bounded(sym) for sym in symbols]
    raw = await asyncio.gather(*tasks)

    results: list[dict[str, Any]] = []
    for item in raw:
        if item is None:
            continue
        if item["probability"] < min_probability:
            continue
        if direction == "bullish" and item["direction"] != "bullish":
            continue
        if direction == "bearish" and item["direction"] != "bearish":
            continue
        results.append(item)

    # Sort by probability descending, then expected_move_pct descending
    results.sort(key=lambda x: (-x["probability"], -x["expected_move_pct"]))

    bullish_n = sum(1 for r in results if r["direction"] == "bullish")
    bearish_n = len(results) - bullish_n
    avg_move  = round(
        sum(r["expected_move_pct"] for r in results) / len(results), 2
    ) if results else 0.0
    avg_rr    = round(
        sum(r["rr"] for r in results if r["rr"]) /
        max(1, sum(1 for r in results if r["rr"])), 2
    ) if results else 0.0

    return {
        "results": results,
        "horizon": horizon,
        "total": len(results),
        "bullish_count": bullish_n,
        "bearish_count": bearish_n,
        "avg_expected_move_pct": avg_move,
        "avg_rr": avg_rr,
        "threshold_pct": 3.0 if horizon == "weekly" else 10.0,
        "symbols_scanned": len(symbols),
        "direction_filter": direction,
    }


@router.get("/summary")
async def probables_summary() -> dict[str, Any]:
    """Lightweight summary: counts for both horizons at default settings."""
    fyers = get_fyers_client()
    if not fyers.is_authenticated:
        return {
            "weekly": {"total": 0, "bullish": 0, "bearish": 0},
            "monthly": {"total": 0, "bullish": 0, "bearish": 0},
            "note": "Not authenticated",
        }

    async def _run(horizon: str, days_back: int) -> dict[str, Any]:
        sem = asyncio.Semaphore(_CONCURRENCY)

        async def _b(sym: str) -> dict[str, Any] | None:
            async with sem:
                candles = await _fetch_candles(fyers, sym, days_back)
                return _analyse(sym, candles, horizon)

        raw = await asyncio.gather(*[_b(s) for s in _SYMBOLS])
        items = [x for x in raw if x and x["probability"] >= 50]
        bull = sum(1 for i in items if i["direction"] == "bullish")
        return {"total": len(items), "bullish": bull, "bearish": len(items) - bull}

    weekly_task  = _run("weekly", 100)
    monthly_task = _run("monthly", 300)
    weekly, monthly = await asyncio.gather(weekly_task, monthly_task)

    return {"weekly": weekly, "monthly": monthly}
