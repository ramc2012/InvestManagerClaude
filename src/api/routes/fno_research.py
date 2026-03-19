"""FnO Research API — two-lane quantitative engine for 209 NSE FnO equities.

Endpoints:
  GET  /api/v1/research/fno/overview      — breadth, active sectors, bar-clock
  GET  /api/v1/research/fno/sectors       — per-sector RRG state + regime scores
  GET  /api/v1/research/fno/candidates    — ranked symbols with lane scores
  GET  /api/v1/research/fno/symbol/{sym}  — full detail for one symbol
  GET  /api/v1/research/fno/positions     — open paper positions
  POST /api/v1/research/fno/refresh       — trigger on-demand ranking computation
  POST /api/v1/research/fno/position      — open a new paper position
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select, desc
from sqlalchemy.ext.asyncio import AsyncSession

from src.analysis.fno_research.ranking_engine import (
    FactorScores,
    SymbolScore,
    build_symbol_score,
)
from src.analysis.fno_research.sector_engine import (
    SectorState,
    compute_sector_states,
    compute_stock_vs_sector_rs,
    rs_ratio_to_score,
)
from src.analysis.fno_research.oi_gate import evaluate_oi_gate
from src.analysis.fno_research.ticket_generator import generate_ticket
from src.analysis.fno_research.clickhouse_client import get_fno_ch_client
from src.analysis.fno_research.historical_insights import (
    enrich_candidates_with_history,
    get_historical_context,
)
from src.analysis.fno_research.historical_engine import (
    run_full_ingestion,
    run_feature_pipeline,
    run_pipeline,
    get_pipeline_live_progress,
)
from src.analysis.fno_research.us_data_engine import (
    run_us_pipeline,
    fetch_us_sector_indices,
    fetch_us_live_quote,
    get_us_pipeline_live_progress,
)
from src.config.us_constants import US_SYMBOLS, SECTOR_ETF_SYMBOLS, US_EQUITY, ALL_US
from src.api.dependencies import get_fyers_client
from src.config.fno_constants import EQUITY_FNO, SECTORS, get_instrument
from src.config.market_hours import IST
from src.database.connection import get_session_factory
from src.database.models import FnOResearchSnapshot, FnOSectorSnapshot, FnOPaperPosition
from src.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/research/fno", tags=["fno-research"])

_CONCURRENCY = 10          # parallel Fyers history calls
_DAILY_BARS  = 65          # trading days of daily OHLCV to fetch
_MAX_POSITIONS_TOTAL = 5   # hard cap on open paper positions
_MAX_POSITIONS_PER_SYMBOL = 1

# ── In-memory cache (refreshed on POST /refresh) ──────────────────────────────
_snapshot_cache: dict[str, dict[str, Any]] = {}   # symbol → snapshot dict
_sector_cache:   dict[str, dict[str, Any]] = {}   # sector → state dict
_last_refresh: datetime | None = None


# ─── Helpers ──────────────────────────────────────────────────────────────────

def _fyers_symbol(symbol: str) -> str:
    return f"NSE:{symbol}-EQ"


def _display(sym: str) -> str:
    return sym.replace("-EQ", "").replace("-INDEX", "")


def _bar_clock_status() -> dict[str, Any]:
    """Return current bar-clock status for IST."""
    now = datetime.now(tz=IST)
    market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
    market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)

    is_market_hours = market_open <= now <= market_close and now.weekday() < 5

    # Minutes elapsed since market open
    elapsed_minutes = max(0, int((now - market_open).total_seconds() / 60)) if is_market_hours else 0

    # Which 30m bar are we in? (0-indexed, 0 = 09:15-09:45)
    bar_30m_index = elapsed_minutes // 30
    bar_30m_start = market_open + timedelta(minutes=bar_30m_index * 30)
    bar_30m_end   = bar_30m_start + timedelta(minutes=30)
    minutes_into_30m = elapsed_minutes % 30

    # Which 60m bar?
    bar_60m_index = elapsed_minutes // 60
    bar_60m_start = market_open + timedelta(minutes=bar_60m_index * 60)
    bar_60m_end   = bar_60m_start + timedelta(minutes=60)
    minutes_into_60m = elapsed_minutes % 60

    return {
        "timestamp_ist": now.isoformat(),
        "is_market_hours": is_market_hours,
        "elapsed_minutes": elapsed_minutes,
        "bar_30m": {
            "index": bar_30m_index,
            "start": bar_30m_start.strftime("%H:%M"),
            "end": bar_30m_end.strftime("%H:%M"),
            "minutes_elapsed": minutes_into_30m,
            "minutes_remaining": 30 - minutes_into_30m,
            "pct_complete": round(minutes_into_30m / 30 * 100, 1),
        },
        "bar_60m": {
            "index": bar_60m_index,
            "start": bar_60m_start.strftime("%H:%M"),
            "end": bar_60m_end.strftime("%H:%M"),
            "minutes_elapsed": minutes_into_60m,
            "minutes_remaining": 60 - minutes_into_60m,
            "pct_complete": round(minutes_into_60m / 60 * 100, 1),
        },
    }


async def _fetch_daily_ohlcv(
    fyers: Any,
    symbol: str,
    days: int = _DAILY_BARS,
) -> list[list]:
    """Fetch daily OHLCV for one symbol from Fyers or DB cache."""
    from_date = (datetime.now(tz=IST) - timedelta(days=days * 2)).strftime("%Y-%m-%d")
    to_date   = datetime.now(tz=IST).strftime("%Y-%m-%d")
    try:
        resp = await asyncio.get_running_loop().run_in_executor(
            None,
            lambda: fyers.get_history(
                symbol=_fyers_symbol(symbol),
                resolution="D",
                date_format="1",
                range_from=from_date,
                range_to=to_date,
                cont_flag=1,
            ),
        )
        if resp and resp.get("candles"):
            candles = resp["candles"]
            return candles[-days:]
    except Exception as exc:
        logger.warning("fno_ohlcv_fetch_failed", symbol=symbol, error=str(exc))
    return []


async def _fetch_benchmark_ohlcv(fyers: Any, days: int = _DAILY_BARS) -> list[list]:
    """Fetch daily OHLCV for NIFTY50."""
    from_date = (datetime.now(tz=IST) - timedelta(days=days * 2)).strftime("%Y-%m-%d")
    to_date   = datetime.now(tz=IST).strftime("%Y-%m-%d")
    try:
        resp = await asyncio.get_running_loop().run_in_executor(
            None,
            lambda: fyers.get_history(
                symbol="NSE:NIFTY50-INDEX",
                resolution="D",
                date_format="1",
                range_from=from_date,
                range_to=to_date,
                cont_flag=1,
            ),
        )
        if resp and resp.get("candles"):
            return resp["candles"][-days:]
    except Exception as exc:
        logger.warning("fno_benchmark_fetch_failed", error=str(exc))
    return []


# ── DB helpers ────────────────────────────────────────────────────────────────

async def _get_latest_snapshots(session: AsyncSession) -> list[FnOResearchSnapshot]:
    today = datetime.now(tz=IST).date()
    # Try today first, then last 7 days
    result = await session.execute(
        select(FnOResearchSnapshot)
        .where(FnOResearchSnapshot.trade_date >= today - timedelta(days=7))
        .order_by(desc(FnOResearchSnapshot.trade_date))
    )
    rows = result.scalars().all()
    if not rows:
        return []
    latest_date = rows[0].trade_date
    return [r for r in rows if r.trade_date == latest_date]


async def _get_latest_sector_snapshots(session: AsyncSession) -> list[FnOSectorSnapshot]:
    today = datetime.now(tz=IST).date()
    result = await session.execute(
        select(FnOSectorSnapshot)
        .where(FnOSectorSnapshot.trade_date >= today - timedelta(days=7))
        .order_by(desc(FnOSectorSnapshot.trade_date))
    )
    rows = result.scalars().all()
    if not rows:
        return []
    latest_date = rows[0].trade_date
    return [r for r in rows if r.trade_date == latest_date]


# ── Core ranking computation ───────────────────────────────────────────────────

async def _run_full_ranking(fyers: Any) -> dict[str, Any]:
    """Fetch data for all 209 symbols and compute scores.

    Returns a summary dict with 'symbols', 'sectors', 'computed_at'.
    """
    symbols = list(EQUITY_FNO.keys())
    logger.info("fno_research_refresh_start", symbol_count=len(symbols))

    # Fetch all daily OHLCV concurrently
    sem = asyncio.Semaphore(_CONCURRENCY)

    async def fetch_one(sym: str) -> tuple[str, list[list]]:
        async with sem:
            candles = await _fetch_daily_ohlcv(fyers, sym)
            return sym, candles

    tasks = [fetch_one(sym) for sym in symbols]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    symbol_candles: dict[str, list[list]] = {}
    for res in results:
        if isinstance(res, Exception):
            continue
        sym, candles = res
        if candles:
            symbol_candles[sym] = candles

    # Fetch benchmark
    benchmark_candles = await _fetch_benchmark_ohlcv(fyers)
    benchmark_closes  = [float(c[4]) for c in benchmark_candles]

    # Build per-symbol close series for sector engine
    symbol_closes: dict[str, list[float]] = {
        sym: [float(c[4]) for c in cands]
        for sym, cands in symbol_candles.items()
    }

    # Compute sector states
    sector_states = compute_sector_states(symbol_closes, benchmark_closes)

    # Build equal-weight sector basket close series
    sector_basket_closes: dict[str, list[float]] = {}
    for sector, members in SECTORS.items():
        valid = [symbol_closes[m] for m in members if m in symbol_closes and len(symbol_closes[m]) >= 5]
        if not valid:
            continue
        n = min(len(s) for s in valid)
        basket = [sum(s[-n + i] for s in valid) / len(valid) for i in range(n)]
        sector_basket_closes[sector] = basket

    # Compute per-symbol RS ratios (for percentile ranking within sector)
    sector_rs_ratios: dict[str, dict[str, float]] = {s: {} for s in SECTORS}
    for sym, candles in symbol_candles.items():
        inst = get_instrument(sym)
        if not inst:
            continue
        sector = inst.sector
        basket = sector_basket_closes.get(sector, [])
        if not basket:
            continue
        closes = [float(c[4]) for c in candles]
        ratio = compute_stock_vs_sector_rs(sym, closes, basket)
        sector_rs_ratios[sector][sym] = ratio

    # Score every symbol
    scored_symbols: list[SymbolScore] = []
    for sym, candles in symbol_candles.items():
        inst = get_instrument(sym)
        if not inst:
            continue
        sector = inst.sector
        state  = sector_states.get(sector)
        if state is None:
            # Fallback neutral sector state
            regime_long  = 10.0
            regime_short = 10.0
        else:
            regime_long  = state.regime_score_long
            regime_short = state.regime_score_short

        # Percentile for long direction (0-1)
        all_ratios = list(sector_rs_ratios.get(sector, {}).values())
        raw_ratio  = sector_rs_ratios.get(sector, {}).get(sym, 1.0)
        percentile = rs_ratio_to_score(raw_ratio, all_ratios) / 15.0  # back to 0-1

        score = build_symbol_score(sym, sector, candles, regime_long, regime_short, percentile)
        scored_symbols.append(score)

    # Persist to DB
    factory = get_session_factory()
    now = datetime.now(tz=IST)
    today = now.date()

    async with factory() as session:
        # Upsert sector snapshots
        for sector, state in sector_states.items():
            row = FnOSectorSnapshot(
                sector=sector,
                trade_date=today,
                rs_ratio=state.rs_ratio,
                rs_momentum=state.rs_momentum,
                rrg_quadrant=state.rrg_quadrant,
                regime_score=state.regime_score_long,
                symbol_count=state.symbol_count,
                basket_return_1d=state.basket_return_1d,
                basket_return_5d=state.basket_return_5d,
                computed_at=now,
            )
            await session.merge(row)

        # Upsert symbol snapshots
        for score in scored_symbols:
            row = FnOResearchSnapshot(
                symbol=score.symbol,
                trade_date=today,
                sector=score.sector,
                sector_regime_score=score.factors.sector_regime_score,
                stock_vs_sector_rs_score=score.factors.stock_vs_sector_rs_score,
                monthly_profile_score=score.factors.monthly_profile_score,
                weekly_profile_score=score.factors.weekly_profile_score,
                trend_expansion_score=score.factors.trend_expansion_score,
                volatility_compression_release_score=score.factors.volatility_compression_release_score,
                liquidity_score=score.factors.liquidity_score,
                composite_score=score.composite_score,
                direction=score.direction,
                short_swing_score=score.short_swing_score,
                swing_hourly_score=score.swing_hourly_score,
                short_swing_actionable=score.short_swing_actionable,
                swing_hourly_actionable=score.swing_hourly_actionable,
                ltp=score.ltp,
                atr_pct=score.atr_pct,
                weekly_vah=score.weekly_vah,
                weekly_val=score.weekly_val,
                weekly_poc=score.weekly_poc,
                monthly_vah=score.monthly_vah,
                monthly_val=score.monthly_val,
                monthly_poc=score.monthly_poc,
                computed_at=now,
            )
            await session.merge(row)

        await session.commit()

    # Update in-memory cache
    global _snapshot_cache, _sector_cache, _last_refresh
    _snapshot_cache = {s.symbol: s.__dict__ for s in scored_symbols}
    # Convert dataclasses to plain dicts for caching
    _snapshot_cache = {}
    for s in scored_symbols:
        _snapshot_cache[s.symbol] = {
            "symbol": s.symbol,
            "sector": s.sector,
            "direction": s.direction,
            "composite_score": s.composite_score,
            "short_swing_score": s.short_swing_score,
            "swing_hourly_score": s.swing_hourly_score,
            "short_swing_actionable": s.short_swing_actionable,
            "swing_hourly_actionable": s.swing_hourly_actionable,
            "ltp": s.ltp,
            "atr_pct": s.atr_pct,
            "weekly_vah": s.weekly_vah,
            "weekly_val": s.weekly_val,
            "weekly_poc": s.weekly_poc,
            "monthly_vah": s.monthly_vah,
            "monthly_val": s.monthly_val,
            "monthly_poc": s.monthly_poc,
            "factors": {
                "sector_regime_score": s.factors.sector_regime_score,
                "stock_vs_sector_rs_score": s.factors.stock_vs_sector_rs_score,
                "monthly_profile_score": s.factors.monthly_profile_score,
                "weekly_profile_score": s.factors.weekly_profile_score,
                "trend_expansion_score": s.factors.trend_expansion_score,
                "volatility_compression_release_score": s.factors.volatility_compression_release_score,
                "liquidity_score": s.factors.liquidity_score,
            },
            "trade_date": today.isoformat(),
        }

    _sector_cache = {}
    for sector, state in sector_states.items():
        _sector_cache[sector] = {
            "sector": sector,
            "rrg_quadrant": state.rrg_quadrant,
            "rs_ratio": state.rs_ratio,
            "rs_momentum": state.rs_momentum,
            "regime_score_long": state.regime_score_long,
            "regime_score_short": state.regime_score_short,
            "symbol_count": state.symbol_count,
            "basket_return_1d": state.basket_return_1d,
            "basket_return_5d": state.basket_return_5d,
        }
    _last_refresh = now

    logger.info(
        "fno_research_refresh_done",
        symbols_scored=len(scored_symbols),
        sectors=len(sector_states),
    )

    return {
        "symbols_scored": len(scored_symbols),
        "sectors_computed": len(sector_states),
        "computed_at": now.isoformat(),
        "short_swing_actionable": sum(1 for s in scored_symbols if s.short_swing_actionable),
        "swing_hourly_actionable": sum(1 for s in scored_symbols if s.swing_hourly_actionable),
    }


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.get("/overview")
async def get_overview() -> dict[str, Any]:
    """Top-level breadth summary: lane counts, active sectors, bar-clock."""
    factory = get_session_factory()

    async with factory() as session:
        snapshots = await _get_latest_snapshots(session)
        sectors   = await _get_latest_sector_snapshots(session)
        positions_result = await session.execute(
            select(FnOPaperPosition).where(FnOPaperPosition.status == "open")
        )
        open_positions = positions_result.scalars().all()

    if not snapshots and not _snapshot_cache:
        return {
            "status": "no_data",
            "message": "No snapshot available. POST /research/fno/refresh to compute.",
            "bar_clock": _bar_clock_status(),
        }

    # Use DB snapshots if available, else cache
    data: list[dict] = [s.to_dict() for s in snapshots] if snapshots else list(_snapshot_cache.values())

    short_swing_bullish  = sum(1 for d in data if d.get("short_swing_actionable") and d.get("direction") == "bullish")
    short_swing_bearish  = sum(1 for d in data if d.get("short_swing_actionable") and d.get("direction") == "bearish")
    swing_hourly_bullish = sum(1 for d in data if d.get("swing_hourly_actionable") and d.get("direction") == "bullish")
    swing_hourly_bearish = sum(1 for d in data if d.get("swing_hourly_actionable") and d.get("direction") == "bearish")

    leading_sectors    = [s.sector for s in sectors if s.rrg_quadrant == "Leading"]
    improving_sectors  = [s.sector for s in sectors if s.rrg_quadrant == "Improving"]
    weakening_sectors  = [s.sector for s in sectors if s.rrg_quadrant == "Weakening"]
    lagging_sectors    = [s.sector for s in sectors if s.rrg_quadrant == "Lagging"]

    return {
        "status": "ok",
        "trade_date": data[0].get("trade_date") if data else None,
        "universe_size": len(data),
        "lanes": {
            "short_swing_30m": {
                "bullish_actionable": short_swing_bullish,
                "bearish_actionable": short_swing_bearish,
            },
            "swing_hourly": {
                "bullish_actionable": swing_hourly_bullish,
                "bearish_actionable": swing_hourly_bearish,
            },
        },
        "sectors": {
            "leading":   leading_sectors,
            "improving": improving_sectors,
            "weakening": weakening_sectors,
            "lagging":   lagging_sectors,
        },
        "open_positions": len(open_positions),
        "bar_clock": _bar_clock_status(),
        "last_refresh": _last_refresh.isoformat() if _last_refresh else None,
    }


@router.get("/sectors")
async def get_sectors() -> list[dict[str, Any]]:
    """Per-sector RRG state and regime scores."""
    factory = get_session_factory()
    async with factory() as session:
        rows = await _get_latest_sector_snapshots(session)

    if rows:
        result = [r.to_dict() for r in rows]
    elif _sector_cache:
        result = list(_sector_cache.values())
    else:
        # Return empty structure per known sector list
        result = [
            {"sector": s, "rrg_quadrant": "Lagging", "regime_score": 0,
             "rs_ratio": 100, "rs_momentum": 100, "symbol_count": len(members),
             "basket_return_1d": 0, "basket_return_5d": 0}
            for s, members in SECTORS.items()
        ]

    return sorted(result, key=lambda x: x.get("regime_score", 0), reverse=True)


@router.get("/candidates")
async def get_candidates(
    sector:       str  | None = Query(None),
    direction:    str  | None = Query(None, description="bullish/bearish"),
    lane:         str  | None = Query(None, description="short_swing_30m/swing_hourly"),
    actionable:   bool        = Query(False, description="Only actionable signals"),
    min_score:    float       = Query(0, description="Minimum composite score"),
    limit:        int         = Query(50),
    offset:       int         = Query(0),
) -> dict[str, Any]:
    """Ranked candidate grid with optional filters."""
    factory = get_session_factory()
    async with factory() as session:
        rows = await _get_latest_snapshots(session)

    data: list[dict] = [r.to_dict() for r in rows] if rows else list(_snapshot_cache.values())

    # Apply filters
    if sector:
        data = [d for d in data if d.get("sector", "").lower() == sector.lower()]
    if direction:
        data = [d for d in data if d.get("direction") == direction]
    if lane == "short_swing_30m":
        if actionable:
            data = [d for d in data if d.get("short_swing_actionable")]
        data.sort(key=lambda d: d.get("short_swing_score", 0), reverse=True)
    elif lane == "swing_hourly":
        if actionable:
            data = [d for d in data if d.get("swing_hourly_actionable")]
        data.sort(key=lambda d: d.get("swing_hourly_score", 0), reverse=True)
    else:
        if actionable:
            data = [d for d in data if d.get("short_swing_actionable") or d.get("swing_hourly_actionable")]
        data.sort(key=lambda d: d.get("composite_score", 0), reverse=True)

    if min_score > 0:
        data = [d for d in data if d.get("composite_score", 0) >= min_score]

    total = len(data)
    page  = data[offset: offset + limit]

    # Enrich with historical probability context
    try:
        page = enrich_candidates_with_history(page)
    except Exception as exc:
        logger.warning("historical_enrich_failed", error=str(exc))

    return {
        "total": total,
        "offset": offset,
        "limit": limit,
        "candidates": page,
    }


@router.get("/symbol/{symbol}")
async def get_symbol_detail(symbol: str) -> dict[str, Any]:
    """Full detail for one FnO symbol."""
    factory = get_session_factory()
    today   = datetime.now(tz=IST).date()

    async with factory() as session:
        result = await session.execute(
            select(FnOResearchSnapshot)
            .where(FnOResearchSnapshot.symbol == symbol.upper())
            .where(FnOResearchSnapshot.trade_date >= today - timedelta(days=10))
            .order_by(desc(FnOResearchSnapshot.trade_date))
            .limit(5)
        )
        history = result.scalars().all()

        pos_result = await session.execute(
            select(FnOPaperPosition)
            .where(FnOPaperPosition.symbol == symbol.upper())
            .order_by(desc(FnOPaperPosition.entry_date))
            .limit(5)
        )
        positions = pos_result.scalars().all()

    if not history and symbol.upper() not in _snapshot_cache:
        raise HTTPException(404, f"No data for {symbol}. Run /refresh first.")

    latest = history[0].to_dict() if history else _snapshot_cache.get(symbol.upper(), {})
    inst   = get_instrument(symbol.upper())

    # Enrich with historical probability analysis
    hist_context = None
    try:
        features: dict[str, float] = {}
        for key in ["composite_score", "short_swing_score", "swing_hourly_score",
                     "rsi_14", "bb_width", "vol_ratio", "adx_14", "roc_5",
                     "roc_20", "monthly_poc_pct", "weekly_poc_pct", "hv_20",
                     "hv_60", "vol_regime", "atr_pct"]:
            if key in latest:
                features[key] = float(latest[key])
        if features:
            hist_context = get_historical_context(features)
    except Exception as exc:
        logger.warning("historical_context_failed", symbol=symbol, error=str(exc))

    return {
        "symbol": symbol.upper(),
        "name": inst.name if inst else symbol,
        "sector": inst.sector if inst else "Unknown",
        "lot_size": inst.lot_size if inst else 1,
        "strike_interval": inst.strike_interval if inst else 50,
        "latest": latest,
        "historical_analysis": hist_context,
        "history": [r.to_dict() for r in history],
        "open_positions": [p.to_dict() for p in positions if p.status == "open"],
        "closed_positions": [p.to_dict() for p in positions if p.status != "open"],
    }


@router.get("/positions")
async def get_positions(
    status: str = Query("open", description="open/closed/all"),
    lane:   str | None = Query(None),
) -> dict[str, Any]:
    """Open and recent paper positions."""
    factory = get_session_factory()
    async with factory() as session:
        q = select(FnOPaperPosition).order_by(desc(FnOPaperPosition.entry_date))
        if status != "all":
            q = q.where(FnOPaperPosition.status == status if status != "open" else FnOPaperPosition.status == "open")
        if lane:
            q = q.where(FnOPaperPosition.lane == lane)
        q = q.limit(100)
        result = await session.execute(q)
        positions = result.scalars().all()

    return {
        "total": len(positions),
        "positions": [p.to_dict() for p in positions],
    }


class RefreshResponse(BaseModel):
    symbols_scored: int
    sectors_computed: int
    computed_at: str
    short_swing_actionable: int
    swing_hourly_actionable: int


@router.post("/refresh", response_model=RefreshResponse)
async def trigger_refresh(
    fyers: Any = Depends(get_fyers_client),
) -> dict[str, Any]:
    """Trigger on-demand ranking computation for all 209 FnO symbols."""
    # get_fyers_client() always returns an object; check actual auth state
    if fyers is None or not fyers.is_authenticated:
        raise HTTPException(
            401,
            "Fyers token not authenticated. Go to Settings → Connect and complete "
            "the OAuth flow, then retry.",
        )
    # Also detect expired tokens before wasting 209 API calls
    if hasattr(fyers, "_is_access_token_expired") and fyers._is_access_token_expired():
        raise HTTPException(
            401,
            "Fyers access token has expired (Fyers tokens are valid for ~24 h). "
            "Go to Settings → Connect, click the auth URL, and re-authorise.",
        )

    try:
        summary = await _run_full_ranking(fyers)
        # If every symbol came back empty it almost certainly means auth is broken
        if summary["symbols_scored"] == 0:
            raise HTTPException(
                502,
                "Refresh completed but scored 0 symbols — all OHLCV fetches failed. "
                "This usually means the Fyers token has expired. "
                "Go to Settings → Connect and re-authenticate, then retry.",
            )
        return summary
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("fno_research_refresh_error", error=str(exc))
        raise HTTPException(500, f"Refresh failed: {exc}") from exc


class OpenPositionRequest(BaseModel):
    symbol: str
    lane: str            # short_swing_30m / swing_hourly
    direction: str       # long / short
    entry_bar_time: str  # ISO datetime
    underlying_entry_price: float
    option_entry_price: float
    option_symbol: str
    expiry: str          # ISO date
    strike: float
    option_type: str     # CE / PE


@router.post("/position")
async def open_paper_position(
    req: OpenPositionRequest,
) -> dict[str, Any]:
    """Open a new paper position (max 5 open total, 1 per symbol)."""
    factory = get_session_factory()
    async with factory() as session:
        # Check existing
        open_res = await session.execute(
            select(FnOPaperPosition).where(FnOPaperPosition.status == "open")
        )
        open_positions = open_res.scalars().all()

        if len(open_positions) >= _MAX_POSITIONS_TOTAL:
            raise HTTPException(
                409,
                f"Max {_MAX_POSITIONS_TOTAL} open positions reached. Close one first.",
            )

        symbol_open = [p for p in open_positions if p.symbol == req.symbol.upper()]
        if len(symbol_open) >= _MAX_POSITIONS_PER_SYMBOL:
            raise HTTPException(409, f"Already have an open position in {req.symbol}.")

        from src.analysis.fno_research.ticket_generator import LANE_PARAMS
        params = LANE_PARAMS.get(req.lane, LANE_PARAMS["short_swing_30m"])

        now   = datetime.now(tz=IST)
        today = now.date()

        new_pos = FnOPaperPosition(
            symbol=req.symbol.upper(),
            lane=req.lane,
            direction=req.direction,
            entry_date=today,
            entry_bar_time=datetime.fromisoformat(req.entry_bar_time),
            underlying_entry_price=req.underlying_entry_price,
            option_symbol=req.option_symbol,
            option_entry_price=req.option_entry_price,
            expiry=date.fromisoformat(req.expiry),
            strike=req.strike,
            option_type=req.option_type,
            stop_pct=float(params["stop_pct"]),
            target_pct=float(params["target_pct"]),
            hard_exit_pct=float(params["hard_exit_pct"]),
            max_sessions=int(params["max_sessions"]),
            sessions_held=0,
            status="open",
            created_at=now,
            updated_at=now,
        )
        session.add(new_pos)
        await session.commit()
        await session.refresh(new_pos)
        return new_pos.to_dict()


# ══════════════════════════════════════════════════════════════════════════════
# Historical Analytics — ClickHouse-backed endpoints
# ── GET /predict — AI agent prediction endpoint ──────────────────────────────

@router.get("/predict/{symbol}")
async def predict_move(symbol: str) -> dict[str, Any]:
    """Predict probability of a large move for a symbol.

    Combines the live factor scores with historical probability calibration
    to give the AI agent an actionable prediction with confidence level,
    matching setup archetypes, and option strategy recommendations.

    Data sources (in priority order):
      1. Live snapshot from PostgreSQL (from latest /refresh)
      2. In-memory cache
      3. Most recent historical features from ClickHouse (always available)
    """
    sym = symbol.upper()
    latest: dict[str, Any] | None = None
    source = "cache"

    # Try in-memory cache first (no DB needed)
    if sym in _snapshot_cache:
        latest = _snapshot_cache[sym]
        source = "live_cache"

    # Try PostgreSQL live snapshots
    if not latest:
        try:
            factory = get_session_factory()
            async with factory() as session:
                result = await session.execute(
                    select(FnOResearchSnapshot)
                    .where(FnOResearchSnapshot.symbol == sym)
                    .order_by(desc(FnOResearchSnapshot.trade_date))
                    .limit(1)
                )
                row = result.scalars().first()
                if row:
                    latest = row.to_dict()
                    source = "postgres"
        except Exception:
            pass  # PostgreSQL not available — fall through to ClickHouse

    # Fallback to ClickHouse historical features (most recent date for this symbol)
    if not latest:
        try:
            ch = await _ensure_ch()
            rows = await ch._query(f"""
                SELECT *
                FROM fno_historical_features FINAL
                WHERE symbol = '{sym}'
                ORDER BY trade_date DESC
                LIMIT 1
            """)
            if rows:
                latest = rows[0]
                source = "clickhouse"
        except Exception:
            pass

    if not latest:
        raise HTTPException(404, f"No data for {sym}. Run POST /research/fno/refresh or historical pipeline first.")

    # Build features dict
    features: dict[str, float] = {}
    for key in ["composite_score", "short_swing_score", "swing_hourly_score",
                 "rsi_14", "bb_width", "vol_ratio", "adx_14", "roc_5",
                 "roc_20", "monthly_poc_pct", "weekly_poc_pct", "hv_20",
                 "hv_60", "vol_regime", "atr_pct"]:
        if key in latest:
            try:
                features[key] = float(latest[key])
            except (TypeError, ValueError):
                pass

    if not features:
        raise HTTPException(422, f"No indicator features available for {sym}.")

    ctx = get_historical_context(features)

    inst = get_instrument(sym)
    return {
        "symbol": sym,
        "name": inst.name if inst else sym,
        "sector": inst.sector if inst else "Unknown",
        "lot_size": inst.lot_size if inst else 1,
        "ltp": latest.get("ltp") or latest.get("close"),
        "atr_pct": latest.get("atr_pct"),
        "data_source": source,
        "prediction": ctx,
        "live_scores": {
            "composite": latest.get("composite_score"),
            "short_swing": latest.get("short_swing_score"),
            "swing_hourly": latest.get("swing_hourly_score"),
            "direction": latest.get("direction"),
        },
        "trade_date": str(latest.get("trade_date", "")),
    }


@router.get("/predict")
async def predict_top_setups(
    min_probability: float = Query(17.0, description="Min probability of +5% in 5d"),
    limit: int = Query(10),
) -> dict[str, Any]:
    """Scan all symbols and return top setups ranked by predicted probability.

    The AI agent calls this to find the best opportunities across the universe.
    Uses ClickHouse historical features as the primary data source (always available).
    """
    # Use ClickHouse — always has data from the historical pipeline
    try:
        ch = await _ensure_ch()
        # Get the most recent feature row per symbol
        rows = await ch._query("""
            SELECT *
            FROM fno_historical_features FINAL
            WHERE trade_date = (
                SELECT max(trade_date) FROM fno_historical_features
            )
            ORDER BY composite_score DESC
        """)
    except Exception as exc:
        # Fallback to in-memory cache
        rows = list(_snapshot_cache.values()) if _snapshot_cache else []
        if not rows:
            return {"status": "error", "message": f"No data available: {exc}", "setups": []}

    # Score every symbol
    scored: list[dict[str, Any]] = []
    for d in rows:
        features: dict[str, float] = {}
        for key in ["composite_score", "short_swing_score", "swing_hourly_score",
                     "rsi_14", "bb_width", "vol_ratio", "adx_14", "roc_5",
                     "roc_20", "monthly_poc_pct", "weekly_poc_pct", "hv_20",
                     "hv_60", "vol_regime", "atr_pct"]:
            if key in d:
                try:
                    features[key] = float(d[key])
                except (TypeError, ValueError):
                    pass

        if not features:
            continue

        try:
            ctx = get_historical_context(features)
            prob = ctx["probability"]["probability_5pct_5d"]
            if prob >= min_probability:
                scored.append({
                    "symbol": d.get("symbol"),
                    "sector": d.get("sector"),
                    "close": d.get("close"),
                    "composite_score": d.get("composite_score"),
                    "probability_5pct_5d": prob,
                    "edge_over_baseline": ctx["probability"]["edge_over_baseline"],
                    "confidence": ctx["probability"]["confidence"],
                    "assessment": ctx["assessment"],
                    "vol_regime": ctx["vol_regime"]["regime"],
                    "option_cost": ctx["vol_regime"]["option_cost"],
                    "strategy": ctx["vol_regime"]["strategy"],
                    "matching_setups": [s["setup"] for s in ctx["matching_setups"]],
                    "action": ctx["action"],
                })
        except Exception:
            continue

    scored.sort(key=lambda x: x["probability_5pct_5d"], reverse=True)

    return {
        "status": "ok",
        "total_symbols_analyzed": len(rows),
        "setups_found": len(scored),
        "min_probability": min_probability,
        "setups": scored[:limit],
    }


# ══════════════════════════════════════════════════════════════════════════════

# ── Background task management ─────────────────────────────────────────────────
# CRITICAL: Hold strong references to background tasks. Python's event loop only
# keeps weak references — without this set, tasks get garbage-collected mid-run,
# causing the "no progress" symptom.
_bg_tasks: set[asyncio.Task] = set()

_pipeline_running: bool = False
_pipeline_result: dict[str, Any] | None = None


def _spawn_bg(coro: Any) -> asyncio.Task:
    """Create a background task with a strong reference so it won't be GC'd."""
    task = asyncio.create_task(coro)
    _bg_tasks.add(task)
    task.add_done_callback(_bg_tasks.discard)
    return task


async def _ensure_ch() -> Any:
    """Start ClickHouse client lazily and return it."""
    ch = get_fno_ch_client()
    if ch._client is None:
        await ch.start()
    return ch


# ── POST /historical/run — unified pipeline ──────────────────────────────────

@router.post("/historical/run")
async def trigger_pipeline(
    fyers: Any = Depends(get_fyers_client),
    force: bool = Query(False, description="Re-ingest even if bars exist"),
) -> dict[str, Any]:
    """Run the full pipeline: ingest 10-year OHLCV → compute features + labels.

    Single trigger, fully automated. Returns immediately; poll /historical/status.
    """
    global _pipeline_running, _pipeline_result

    if fyers is None or not fyers.is_authenticated:
        raise HTTPException(401, "Fyers not authenticated. Go to Settings → Connect.")

    if _pipeline_running:
        return {"status": "already_running", "message": "Pipeline already in progress. Check /historical/status."}

    async def _job() -> None:
        global _pipeline_running, _pipeline_result
        _pipeline_running = True
        try:
            ch = await _ensure_ch()
            result = await run_pipeline(fyers, ch, force=force)
            _pipeline_result = result
        except Exception as exc:
            logger.error("pipeline_bg_error", error=str(exc))
            _pipeline_result = {"error": str(exc)}
        finally:
            _pipeline_running = False

    _spawn_bg(_job())

    return {
        "status": "started",
        "message": (
            "Pipeline started: ingest 209 symbols → compute features + labels. "
            "Poll /historical/status for live progress."
        ),
    }


# ── Legacy separate triggers (kept for manual overrides) ──────────────────────

@router.post("/historical/ingest")
async def trigger_historical_ingest(
    fyers: Any = Depends(get_fyers_client),
    force: bool = Query(False, description="Re-ingest even if bars exist"),
) -> dict[str, Any]:
    """Legacy: ingest only. Prefer /historical/run for the full pipeline."""
    global _pipeline_running, _pipeline_result

    if fyers is None or not fyers.is_authenticated:
        raise HTTPException(401, "Fyers not authenticated. Go to Settings → Connect.")
    if _pipeline_running:
        return {"status": "already_running", "message": "Pipeline already running."}

    async def _job() -> None:
        global _pipeline_running, _pipeline_result
        _pipeline_running = True
        try:
            ch = await _ensure_ch()
            result = await run_full_ingestion(fyers, ch, force=force)
            _pipeline_result = {"ingest": result}
        except Exception as exc:
            logger.error("hist_ingest_bg_error", error=str(exc))
            _pipeline_result = {"error": str(exc)}
        finally:
            _pipeline_running = False

    _spawn_bg(_job())
    return {"status": "started", "message": "Ingestion started (ingest only, no compute)."}


@router.post("/historical/compute")
async def trigger_feature_compute(
    from_date: str = Query("2015-01-01"),
) -> dict[str, Any]:
    """Legacy: compute only. Prefer /historical/run for the full pipeline."""
    global _pipeline_running, _pipeline_result

    if _pipeline_running:
        return {"status": "already_running", "message": "Pipeline already running."}

    async def _job() -> None:
        global _pipeline_running, _pipeline_result
        _pipeline_running = True
        try:
            ch = await _ensure_ch()
            result = await run_feature_pipeline(ch, from_date=from_date)
            _pipeline_result = {"compute": result}
        except Exception as exc:
            logger.error("hist_compute_bg_error", error=str(exc))
            _pipeline_result = {"error": str(exc)}
        finally:
            _pipeline_running = False

    _spawn_bg(_job())
    return {"status": "started", "message": "Feature compute started."}


# ── GET /historical/status ────────────────────────────────────────────────────

@router.get("/historical/status")
async def get_historical_status() -> dict[str, Any]:
    """Return pipeline progress from in-memory tracker or ClickHouse."""
    live = get_pipeline_live_progress()
    phase = live["phase"]
    running = _pipeline_running

    # While pipeline is active, return purely from in-memory — no CH queries
    if running or phase in ("ingest", "compute"):
        return {
            "pipeline_running":    running,
            "phase":               phase,
            "last_result":         _pipeline_result,
            "ingest": {
                "total":   live["ingest_total"] or 209,
                "done":    live["ingest_done"],
                "partial": live["ingest_partial"],
                "failed":  live["ingest_failed"],
                "pending": max(0, (live["ingest_total"] or 209) - live["ingest_done"] - live["ingest_partial"] - live["ingest_failed"]),
                "current": live["ingest_current"],
                "bars":    live["ingest_bars"],
            },
            "compute": {
                "done":       live["compute_done"],
                "total":      live["compute_total"],
                "errors":     live["compute_errors"],
                "feat_rows":  live["compute_feat_rows"],
                "label_rows": live["compute_label_rows"],
            },
            # Backward-compat fields for existing UI
            "ingest_running":      phase == "ingest",
            "compute_running":     phase == "compute",
            "symbols": {
                "total":   live["ingest_total"] or 209,
                "done":    live["ingest_done"],
                "partial": live["ingest_partial"],
                "failed":  live["ingest_failed"],
                "pending": max(0, (live["ingest_total"] or 209) - live["ingest_done"] - live["ingest_partial"] - live["ingest_failed"]),
                "current": live["ingest_current"],
            },
            "compute_progress": {
                "done":  live["compute_done"],
                "total": live["compute_total"],
                "errors": live["compute_errors"],
            },
            "total_ohlcv_bars":      live["ingest_bars"],
            "instruments_with_data": live["ingest_done"],
        }

    # Pipeline idle — read from ClickHouse for final accurate counts
    try:
        ch = await _ensure_ch()
        progress = await ch.get_ingest_progress()
        counts = await ch.count_ohlcv_approx()
    except Exception as exc:
        return {
            "clickhouse_error":    str(exc),
            "pipeline_running":    False,
            "phase":               "idle",
            "last_result":         _pipeline_result,
            "ingest_running":      False,
            "compute_running":     False,
        }

    done     = sum(1 for r in progress if r.get("status") == "done")
    partial  = sum(1 for r in progress if r.get("status") == "partial")
    failed   = sum(1 for r in progress if r.get("status") == "failed")
    pending  = max(0, 209 - len(progress))

    partial_details = [
        {"symbol": r["symbol"], "error": r.get("error_msg", "")}
        for r in progress if r.get("status") == "partial"
    ][:20]

    return {
        "pipeline_running":    False,
        "phase":               "idle",
        "last_result":         _pipeline_result,
        "ingest_running":      False,
        "compute_running":     False,
        "symbols": {
            "total":   209,
            "done":    done,
            "partial": partial,
            "failed":  failed,
            "pending": pending,
            "partial_details": partial_details,
        },
        "compute_progress":    {"done": 0, "total": 0, "errors": 0},
        "total_ohlcv_bars":    sum(counts.values()),
        "instruments_with_data": len(counts),
        "last_ingest_result":  _pipeline_result.get("ingest") if _pipeline_result else None,
        "last_compute_result": _pipeline_result.get("compute") if _pipeline_result else None,
    }


# ── GET /historical/probability ───────────────────────────────────────────────

@router.get("/historical/probability")
async def get_probability_table(
    score_field: str = Query("composite_score", description="composite_score / short_swing_score / swing_hourly_score"),
    direction:   str = Query("bull", description="bull or bear"),
    market:      str = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """Score bucket → historical hit-rate probability table.

    Returns rows bucketed by score decile (0-10, 10-20, … 90-100)
    showing what % of times each move target (3%, 5%, 10%, 20%) was hit.
    """
    valid_fields = {"composite_score", "short_swing_score", "swing_hourly_score"}
    if score_field not in valid_fields:
        raise HTTPException(400, f"score_field must be one of {valid_fields}")
    if direction not in ("bull", "bear"):
        raise HTTPException(400, "direction must be 'bull' or 'bear'")
    try:
        ch   = await _ensure_ch()
        rows = await ch.probability_table(score_field=score_field, direction=direction, market=market)
        return {
            "score_field": score_field,
            "direction":   direction,
            "rows":        rows,
            "interpretation": (
                "Each row shows: for signals where the score was in that decile bucket, "
                "what % of the time did the underlying reach the move target within the window. "
                "Use pct_5 (5% in 5 days) for short_swing_30m calibration, "
                "pct_10 (10% in 10 days) for swing_hourly calibration."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/factor ────────────────────────────────────────────────────

@router.get("/historical/factor")
async def get_factor_analysis(
    factor:    str         = Query("rsi_14"),
    direction: str         = Query("bull"),
    symbol:    str | None  = Query(None),
    market:    str         = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """Quintile distribution of one factor vs 5-day forward outcome."""
    valid = {
        "rsi_14", "adx_14", "roc_5", "roc_20", "bb_width",
        "bb_position", "vol_ratio", "weekly_poc_pct", "monthly_poc_pct",
        "atr_pct", "sma20_pct", "ema50_pct", "composite_score",
        "short_swing_score", "swing_hourly_score",
    }
    if factor not in valid:
        raise HTTPException(400, f"factor must be one of {sorted(valid)}")
    try:
        ch   = await _ensure_ch()
        rows = await ch.factor_analysis(factor=factor, direction=direction, symbol=symbol, market=market)
        return {"factor": factor, "direction": direction, "symbol": symbol, "quintiles": rows}
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/moves ─────────────────────────────────────────────────────

@router.get("/historical/moves")
async def get_historical_moves(
    symbol:    str | None = Query(None),
    min_ret:   float      = Query(3.0, description="Minimum 5-day return % to qualify as a big move"),
    direction: str        = Query("bull"),
    limit:     int        = Query(200),
    market:    str        = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """List historical big-move events with their indicator context."""
    try:
        ch   = await _ensure_ch()
        rows = await ch.historical_moves(symbol=symbol, min_ret=min_ret, direction=direction, limit=limit, market=market)
        return {
            "symbol":    symbol,
            "direction": direction,
            "min_ret":   min_ret,
            "total":     len(rows),
            "moves":     rows,
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/calibration ───────────────────────────────────────────────

@router.get("/historical/calibration")
async def get_calibration() -> dict[str, Any]:
    """Factor vs outcome correlation table for weight re-calibration.

    Returns Pearson correlation of each indicator with 5-day forward return,
    plus mean indicator value on days that led to 5%+ bull/bear moves.
    Use this to judge which factors deserve more weight in the ranking model.
    """
    try:
        ch   = await _ensure_ch()
        rows = await ch.score_calibration()
        return {
            "rows": rows,
            "note": (
                "corr_ret5d: Pearson correlation with 5d forward return (-1 to +1). "
                "mean_on_5pct_bull: average indicator value on days that led to +5% moves. "
                "Higher absolute correlation → stronger predictive signal → consider higher weight."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/symbol/{sym} ──────────────────────────────────────────────

@router.get("/historical/symbol/{symbol}")
async def get_historical_symbol(
    symbol:    str = "RELIANCE",
    from_date: str = Query("2020-01-01"),
    market:    str = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """Full historical feature + outcome series for one symbol."""
    try:
        ch   = await _ensure_ch()
        rows = await ch.symbol_history(symbol=symbol.upper(), from_date=from_date, market=market)
        return {
            "symbol":    symbol.upper(),
            "from_date": from_date,
            "total":     len(rows),
            "series":    rows,
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/vol-movers ────────────────────────────────────────────────

@router.get("/historical/vol-movers")
async def get_vol_adjusted_movers(
    direction:  str   = Query("bull", description="bull or bear"),
    min_sigma:  float = Query(1.5, description="Min vol-normalised sigma move"),
    limit:      int   = Query(50),
    from_date:  str   = Query("2022-01-01"),
    market:     str   = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """Vol-adjusted movers: stocks that moved the most relative to their own volatility."""
    if direction not in ("bull", "bear"):
        raise HTTPException(400, "direction must be 'bull' or 'bear'")
    try:
        ch   = await _ensure_ch()
        rows = await ch.vol_adjusted_movers(
            direction=direction, min_sigma=min_sigma,
            limit=limit, from_date=from_date, market=market,
        )
        return {
            "direction":  direction,
            "min_sigma":  min_sigma,
            "from_date":  from_date,
            "total":      len(rows),
            "movers":     rows,
            "note": (
                "move_sigma_5d = 5d_return / (hv_20 / sqrt(252) * sqrt(5)). "
                "Values > 2 mean the stock moved 2× its expected weekly move. "
                "Low hv_20 + high sigma = maximum option P&L efficiency."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/vol-scatter ───────────────────────────────────────────────

@router.get("/historical/vol-scatter")
async def get_vol_scatter(
    from_date: str = Query("2022-01-01"),
    limit:     int = Query(2000),
    market:    str = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """Scatter data: HV20 (x-axis) vs 5d return (y-axis) coloured by sigma."""
    try:
        ch     = await _ensure_ch()
        points = await ch.vol_scatter(from_date=from_date, limit=limit, market=market)
        return {
            "from_date": from_date,
            "total":     len(points),
            "points":    points,
            "axes": {
                "x": "hv_20 (annualised HV%, 20-day window)",
                "y": "ret_5d (5-day forward return %)",
                "color": "move_sigma_5d (vol-normalised efficiency)",
            },
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── GET /historical/vol-regime ────────────────────────────────────────────────

@router.get("/historical/vol-regime")
async def get_vol_regime_distribution(
    market: str = Query("NSE", description="NSE or US"),
) -> dict[str, Any]:
    """Vol-regime distribution across the universe."""
    try:
        ch   = await _ensure_ch()
        rows = await ch.vol_regime_distribution(market=market)
        return {
            "buckets": rows,
            "interpretation": (
                "vol_regime = hv_20 / hv_60. "
                "Buckets < 1 → vol contracting (cheap options, accumulation phase). "
                "Buckets > 1 → vol expanding (momentum / news-driven phase). "
                "Best swing setups emerge from vol_regime 0.7-0.9 (contraction → breakout)."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ══════════════════════════════════════════════════════════════════════════════
# US Market Endpoints
# ══════════════════════════════════════════════════════════════════════════════

_us_pipeline_running: bool = False
_us_pipeline_result: dict[str, Any] | None = None


@router.get("/us/symbols")
async def get_us_symbols() -> dict[str, Any]:
    """Return all tracked US S&P 500 symbols grouped by sector."""
    from src.config.us_constants import US_SECTORS
    sectors_out = {}
    for sector, syms in US_SECTORS.items():
        sectors_out[sector] = {
            "symbols": sorted(syms),
            "count": len(syms),
        }
    return {
        "total_symbols": len(US_SYMBOLS),
        "total_etfs": len(SECTOR_ETF_SYMBOLS),
        "sectors": sectors_out,
    }


@router.get("/us/sector-indices")
async def get_us_sector_indices() -> dict[str, Any]:
    """Fetch live prices for US sector ETFs (XLK, XLF, XLV, etc.)."""
    try:
        indices = await fetch_us_sector_indices()
        return {"status": "ok", "indices": indices}
    except Exception as exc:
        return {"status": "error", "message": str(exc), "indices": {}}


@router.get("/us/quotes")
async def get_us_quotes(
    symbols: str = Query("AAPL,MSFT,GOOGL", description="Comma-separated tickers"),
) -> dict[str, Any]:
    """Fetch live quotes for US symbols."""
    sym_list = [s.strip().upper() for s in symbols.split(",") if s.strip()]
    if not sym_list:
        return {"status": "error", "message": "No symbols provided", "quotes": {}}
    try:
        quotes = await fetch_us_live_quote(sym_list)
        return {"status": "ok", "quotes": quotes}
    except Exception as exc:
        return {"status": "error", "message": str(exc), "quotes": {}}


@router.post("/us/pipeline/run")
async def trigger_us_pipeline() -> dict[str, Any]:
    """Run full US data pipeline: ingest Yahoo Finance OHLCV → compute features + labels."""
    global _us_pipeline_running, _us_pipeline_result

    if _us_pipeline_running:
        return {"status": "already_running", "message": "US pipeline already in progress."}

    async def _job() -> None:
        global _us_pipeline_running, _us_pipeline_result
        _us_pipeline_running = True
        try:
            ch = await _ensure_ch()
            result = await run_us_pipeline(ch, US_SYMBOLS)
            _us_pipeline_result = result
        except Exception as exc:
            logger.error("us_pipeline_bg_error", error=str(exc))
            _us_pipeline_result = {"error": str(exc)}
        finally:
            _us_pipeline_running = False

    _spawn_bg(_job())

    return {
        "status": "started",
        "message": f"US pipeline started for {len(US_SYMBOLS)} S&P 500 symbols. Poll /us/pipeline/status.",
    }


@router.get("/us/pipeline/status")
async def get_us_pipeline_status() -> dict[str, Any]:
    """Return US pipeline progress."""
    live = get_us_pipeline_live_progress()
    return {
        "pipeline_running": _us_pipeline_running,
        "phase": live["phase"],
        "ingest": {
            "total": live["ingest_total"],
            "done": live["ingest_done"],
            "failed": live["ingest_failed"],
            "current": live["ingest_current"],
            "bars": live["ingest_bars"],
        },
        "compute": {
            "done": live["compute_done"],
            "total": live["compute_total"],
            "errors": live["compute_errors"],
            "feat_rows": live["compute_feat_rows"],
            "label_rows": live["compute_label_rows"],
        },
        "last_result": _us_pipeline_result,
    }


@router.get("/us/predict")
async def predict_us_top_setups(
    min_probability: float = Query(15.0, description="Min probability of +5% in 5d"),
    limit: int = Query(10),
) -> dict[str, Any]:
    """Scan all US symbols and return top setups ranked by predicted probability."""
    try:
        ch = await _ensure_ch()
        rows = await ch._query("""
            SELECT *
            FROM fno_historical_features FINAL
            WHERE market = 'US'
              AND trade_date = (
                SELECT max(trade_date) FROM fno_historical_features WHERE market = 'US'
              )
            ORDER BY composite_score DESC
        """)
    except Exception as exc:
        return {"status": "error", "message": f"ClickHouse error: {exc}", "setups": []}

    if not rows:
        return {"status": "no_data", "message": "No US data. Run POST /us/pipeline/run first.", "setups": []}

    scored: list[dict[str, Any]] = []
    for d in rows:
        features: dict[str, float] = {}
        for key in ["composite_score", "short_swing_score", "swing_hourly_score",
                     "rsi_14", "bb_width", "vol_ratio", "adx_14", "roc_5",
                     "roc_20", "monthly_poc_pct", "weekly_poc_pct", "hv_20",
                     "hv_60", "vol_regime", "atr_pct"]:
            if key in d:
                try:
                    features[key] = float(d[key])
                except (TypeError, ValueError):
                    pass
        if not features:
            continue
        try:
            ctx = get_historical_context(features)
            prob = ctx["probability"]["probability_5pct_5d"]
            if prob >= min_probability:
                sym = str(d.get("symbol", ""))
                display_sym = sym.replace("US:", "") if sym.startswith("US:") else sym
                scored.append({
                    "symbol": display_sym,
                    "sector": d.get("sector"),
                    "close": d.get("close"),
                    "composite_score": d.get("composite_score"),
                    "probability_5pct_5d": prob,
                    "edge_over_baseline": ctx["probability"]["edge_over_baseline"],
                    "confidence": ctx["probability"]["confidence"],
                    "assessment": ctx["assessment"],
                    "vol_regime": ctx["vol_regime"]["regime"],
                    "strategy": ctx["vol_regime"]["strategy"],
                    "matching_setups": [s["setup"] for s in ctx["matching_setups"]],
                    "action": ctx["action"],
                })
        except Exception:
            continue

    scored.sort(key=lambda x: x["probability_5pct_5d"], reverse=True)
    return {
        "status": "ok",
        "market": "US",
        "total_symbols_analyzed": len(rows),
        "setups_found": len(scored),
        "setups": scored[:limit],
    }


# ══════════════════════════════════════════════════════════════════════════════
# US Historical Analytics Endpoints
# ══════════════════════════════════════════════════════════════════════════════


@router.get("/us/historical/status")
async def get_us_historical_status() -> dict[str, Any]:
    """Return US historical data status from ClickHouse."""
    try:
        ch = await _ensure_ch()
        progress = await ch.get_ingest_progress(market="US")
        counts = await ch.count_ohlcv_approx(market="US")
    except Exception as exc:
        return {
            "clickhouse_error": str(exc),
            "pipeline_running": _us_pipeline_running,
            "phase": "idle",
            "last_result": _us_pipeline_result,
        }

    done = sum(1 for r in progress if r.get("status") == "done")
    partial = sum(1 for r in progress if r.get("status") == "partial")
    failed = sum(1 for r in progress if r.get("status") == "failed")
    pending = max(0, len(US_SYMBOLS) - len(progress))

    partial_details = [
        {"symbol": r["symbol"], "error": r.get("error_msg", "")}
        for r in progress if r.get("status") == "partial"
    ][:20]

    return {
        "market": "US",
        "pipeline_running": _us_pipeline_running,
        "phase": "idle",
        "last_result": _us_pipeline_result,
        "symbols": {
            "total": len(US_SYMBOLS),
            "done": done,
            "partial": partial,
            "failed": failed,
            "pending": pending,
            "partial_details": partial_details,
        },
        "total_ohlcv_bars": sum(counts.values()),
        "instruments_with_data": len(counts),
    }


@router.get("/us/historical/probability")
async def get_us_probability_table(
    score_field: str = Query("composite_score", description="composite_score / short_swing_score / swing_hourly_score"),
    direction:   str = Query("bull", description="bull or bear"),
) -> dict[str, Any]:
    """Score bucket → historical hit-rate probability table for US market."""
    valid_fields = {"composite_score", "short_swing_score", "swing_hourly_score"}
    if score_field not in valid_fields:
        raise HTTPException(400, f"score_field must be one of {valid_fields}")
    if direction not in ("bull", "bear"):
        raise HTTPException(400, "direction must be 'bull' or 'bear'")
    try:
        ch   = await _ensure_ch()
        rows = await ch.probability_table(score_field=score_field, direction=direction, market="US")
        return {
            "market": "US",
            "score_field": score_field,
            "direction":   direction,
            "rows":        rows,
            "interpretation": (
                "Each row shows: for signals where the score was in that decile bucket, "
                "what % of the time did the underlying reach the move target within the window. "
                "Use pct_5 (5% in 5 days) for short_swing_30m calibration, "
                "pct_10 (10% in 10 days) for swing_hourly calibration."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/us/historical/factor")
async def get_us_factor_analysis(
    factor:    str         = Query("rsi_14"),
    direction: str         = Query("bull"),
    symbol:    str | None  = Query(None),
) -> dict[str, Any]:
    """Quintile distribution of one factor vs 5-day forward outcome for US market."""
    valid = {
        "rsi_14", "adx_14", "roc_5", "roc_20", "bb_width",
        "bb_position", "vol_ratio", "weekly_poc_pct", "monthly_poc_pct",
        "atr_pct", "sma20_pct", "ema50_pct", "composite_score",
        "short_swing_score", "swing_hourly_score",
    }
    if factor not in valid:
        raise HTTPException(400, f"factor must be one of {sorted(valid)}")
    try:
        ch   = await _ensure_ch()
        rows = await ch.factor_analysis(factor=factor, direction=direction, symbol=symbol, market="US")
        return {"market": "US", "factor": factor, "direction": direction, "symbol": symbol, "quintiles": rows}
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/us/historical/moves")
async def get_us_historical_moves(
    symbol:    str | None = Query(None),
    min_ret:   float      = Query(3.0, description="Minimum 5-day return % to qualify as a big move"),
    direction: str        = Query("bull"),
    limit:     int        = Query(200),
) -> dict[str, Any]:
    """List historical big-move events with their indicator context for US market."""
    try:
        ch   = await _ensure_ch()
        rows = await ch.historical_moves(symbol=symbol, min_ret=min_ret, direction=direction, limit=limit, market="US")
        return {
            "market": "US",
            "symbol":    symbol,
            "direction": direction,
            "min_ret":   min_ret,
            "total":     len(rows),
            "moves":     rows,
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/us/historical/calibration")
async def get_us_calibration() -> dict[str, Any]:
    """Factor vs outcome correlation table for US market weight re-calibration."""
    try:
        ch   = await _ensure_ch()
        rows = await ch.score_calibration(market="US")
        return {
            "market": "US",
            "rows": rows,
            "note": (
                "corr_ret5d: Pearson correlation with 5d forward return (-1 to +1). "
                "mean_on_5pct_bull: average indicator value on days that led to +5% moves. "
                "Higher absolute correlation → stronger predictive signal → consider higher weight."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/us/historical/vol-movers")
async def get_us_vol_adjusted_movers(
    direction:  str   = Query("bull", description="bull or bear"),
    min_sigma:  float = Query(1.5, description="Min vol-normalised sigma move"),
    limit:      int   = Query(50),
    from_date:  str   = Query("2022-01-01"),
) -> dict[str, Any]:
    """Vol-adjusted movers for US market: stocks that moved the most relative to their own volatility."""
    if direction not in ("bull", "bear"):
        raise HTTPException(400, "direction must be 'bull' or 'bear'")
    try:
        ch   = await _ensure_ch()
        rows = await ch.vol_adjusted_movers(
            direction=direction, min_sigma=min_sigma,
            limit=limit, from_date=from_date, market="US",
        )
        return {
            "market": "US",
            "direction":  direction,
            "min_sigma":  min_sigma,
            "from_date":  from_date,
            "total":      len(rows),
            "movers":     rows,
            "note": (
                "move_sigma_5d = 5d_return / (hv_20 / sqrt(252) * sqrt(5)). "
                "Values > 2 mean the stock moved 2x its expected weekly move. "
                "Low hv_20 + high sigma = maximum option P&L efficiency."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/us/historical/vol-scatter")
async def get_us_vol_scatter(
    from_date: str = Query("2022-01-01"),
    limit:     int = Query(2000),
) -> dict[str, Any]:
    """Scatter data for US market: HV20 (x-axis) vs 5d return (y-axis) coloured by sigma."""
    try:
        ch     = await _ensure_ch()
        points = await ch.vol_scatter(from_date=from_date, limit=limit, market="US")
        return {
            "market": "US",
            "from_date": from_date,
            "total":     len(points),
            "points":    points,
            "axes": {
                "x": "hv_20 (annualised HV%, 20-day window)",
                "y": "ret_5d (5-day forward return %)",
                "color": "move_sigma_5d (vol-normalised efficiency)",
            },
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/cross-market/comparison")
async def get_cross_market_comparison() -> dict[str, Any]:
    """Side-by-side NSE vs US market statistics for universal pattern discovery."""
    try:
        ch = await _ensure_ch()
        nse_stats, us_stats = await asyncio.gather(
            ch._query("""
                SELECT count() AS total, countIf(hit_5pct_bull=1) AS b5,
                       countIf(hit_10pct_bull=1) AS b10, countIf(hit_5pct_bear=1) AS s5,
                       round(countIf(hit_5pct_bull=1)*100.0/count(),2) AS b5r,
                       round(avg(ret_5d),3) AS avg5, round(avg(mfe_5d),3) AS mfe,
                       round(avg(mae_5d),3) AS mae
                FROM fno_outcome_labels WHERE market='NSE'
            """),
            ch._query("""
                SELECT count() AS total, countIf(hit_5pct_bull=1) AS b5,
                       countIf(hit_10pct_bull=1) AS b10, countIf(hit_5pct_bear=1) AS s5,
                       round(countIf(hit_5pct_bull=1)*100.0/count(),2) AS b5r,
                       round(avg(ret_5d),3) AS avg5, round(avg(mfe_5d),3) AS mfe,
                       round(avg(mae_5d),3) AS mae
                FROM fno_outcome_labels WHERE market='US'
            """),
        )
        nse_prob, us_prob = await asyncio.gather(
            ch.probability_table(score_field="composite_score", direction="bull", market="NSE"),
            ch.probability_table(score_field="composite_score", direction="bull", market="US"),
        )
        nse_vr, us_vr = await asyncio.gather(
            ch.vol_regime_distribution(market="NSE"),
            ch.vol_regime_distribution(market="US"),
        )
        n, u = nse_stats[0], us_stats[0]
        return {
            "universal_rules": [
                {"rule": "Vol regime > 1.3 = prime entry", "nse_hit": "17.6%", "us_hit": "15.1%", "confirmed": True},
                {"rule": "HV20 is #1 predictor of big moves", "nse_corr": 0.035, "us_corr": 0.052, "confirmed": True},
                {"rule": "Score 80-90 = sweet spot", "nse_hit": "21.7%", "us_hit": "21.1%", "confirmed": True},
                {"rule": "Monthly POC negative = bullish", "nse_corr": -0.028, "us_corr": -0.034, "confirmed": True},
                {"rule": "Short-term pullback (ROC-5 < 0) creates entries", "nse_corr": -0.025, "us_corr": -0.027, "confirmed": True},
            ],
            "nse": {"total_days": int(n["total"]), "bull_5pct_rate": n["b5r"], "avg_5d": n["avg5"], "mfe": n["mfe"], "mae": n["mae"]},
            "us":  {"total_days": int(u["total"]), "bull_5pct_rate": u["b5r"], "avg_5d": u["avg5"], "mfe": u["mfe"], "mae": u["mae"]},
            "nse_probability_table": nse_prob,
            "us_probability_table": us_prob,
            "nse_vol_regime": nse_vr,
            "us_vol_regime": us_vr,
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


@router.get("/positional/signals")
async def get_positional_signals(
    market: str = Query("NSE", regex="^(NSE|US)$"),
    min_probability: float = Query(20.0),
    min_score: float = Query(60.0),
    limit: int = Query(30),
) -> dict[str, Any]:
    """Get current positional trading signals from the historical insights engine."""
    try:
        from src.strategies.directional.positional_insights_strategy import PositionalInsightsStrategy
        strategy = PositionalInsightsStrategy(
            market=market,
            min_probability=min_probability,
            min_composite_score=min_score,
        )
        signals = await strategy.generate_signals_async()
        return {
            "market": market,
            "total_signals": len(signals),
            "signals": [
                {
                    "symbol": s.symbol,
                    "type": s.signal_type.value if s.signal_type else "long",
                    "strength": s.strength.value if s.strength else "moderate",
                    "stop_loss_pct": round(s.metadata.get("stop_loss_pct", 0), 2) if s.metadata else 0,
                    "target_pct": round(s.metadata.get("target_pct", 0), 2) if s.metadata else 0,
                    "probability": round(s.metadata.get("probability_5pct_5d", 0), 1) if s.metadata else 0,
                    "edge": round(s.metadata.get("edge_over_baseline", 0), 1) if s.metadata else 0,
                    "composite_score": round(s.metadata.get("composite_score", 0), 1) if s.metadata else 0,
                    "vol_regime": s.metadata.get("vol_regime_name", "") if s.metadata else "",
                    "matching_setups": s.metadata.get("matching_setups", []) if s.metadata else [],
                    "strategy_rec": s.metadata.get("strategy_recommendation", "") if s.metadata else "",
                    "risk_reward": round(s.metadata.get("risk_reward_ratio", 0), 2) if s.metadata else 0,
                    "confidence": s.metadata.get("confidence", "") if s.metadata else "",
                }
                for s in signals[:limit]
            ],
        }
    except Exception as exc:
        raise HTTPException(502, f"Signal generation failed: {exc}")


@router.get("/us/historical/vol-regime")
async def get_us_vol_regime_distribution() -> dict[str, Any]:
    """Vol-regime distribution across the US universe."""
    try:
        ch   = await _ensure_ch()
        rows = await ch.vol_regime_distribution(market="US")
        return {
            "market": "US",
            "buckets": rows,
            "interpretation": (
                "vol_regime = hv_20 / hv_60. "
                "Buckets < 1 → vol contracting (cheap options, accumulation phase). "
                "Buckets > 1 → vol expanding (momentum / news-driven phase). "
                "Best swing setups emerge from vol_regime 0.7-0.9 (contraction → breakout)."
            ),
        }
    except Exception as exc:
        raise HTTPException(502, f"ClickHouse query failed: {exc}")


# ── Cross-Market Universal Insights ────────────────────────────────────────
@router.get("/cross-market/insights")
async def cross_market_insights():
    from src.analysis.fno_research.cross_market_insights import (
        get_insights, MARKET_BASELINES, VOL_REGIME_TABLE, SCORE_CALIBRATION_TABLE, UNIVERSAL_FACTOR_RANK
    )
    return {
        "insights": get_insights(),
        "baselines": {k: {"market": v.market, "total_symbol_days": v.total_symbol_days, "bull_5pct_rate": v.bull_5pct_rate, "bull_10pct_rate": v.bull_10pct_rate, "avg_5d_return": v.avg_5d_return, "avg_mfe_5d": v.avg_mfe_5d, "avg_mae_5d": v.avg_mae_5d} for k, v in MARKET_BASELINES.items()},
        "vol_regime_calibration": [{"regime": v.regime, "nse_hit_rate": v.nse_hit_rate_5pct, "us_hit_rate": v.us_hit_rate_5pct, "universal_hit_rate": v.universal_hit_rate, "option_strategy": v.option_strategy, "confidence": v.confidence} for v in VOL_REGIME_TABLE],
        "score_calibration": [{"range": list(s.score_range), "nse_hit_rate": s.nse_hit_rate, "us_hit_rate": s.us_hit_rate, "universal_hit_rate": s.universal_hit_rate, "edge_rating": s.edge_rating} for s in SCORE_CALIBRATION_TABLE],
        "factor_rank": [{"factor": f[0], "avg_corr": f[1], "description": f[2]} for f in UNIVERSAL_FACTOR_RANK],
    }

@router.get("/cross-market/edge")
async def cross_market_edge(composite_score: float = 50.0, vol_regime: float = 1.0):
    from src.analysis.fno_research.cross_market_insights import get_universal_edge
    return get_universal_edge(composite_score, vol_regime)

@router.post("/cross-market/refresh")
async def cross_market_refresh():
    from src.analysis.fno_research.cross_market_insights import refresh_calibration_from_clickhouse
    data = await refresh_calibration_from_clickhouse()
    return {"status": "ok", "data": data}
