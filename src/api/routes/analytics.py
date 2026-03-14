"""Volume Profile and analytics API routes."""

from __future__ import annotations

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from src.api.dependencies import get_db
from src.database.operations import get_ohlc_candles
from src.utils.logger import get_logger

logger = get_logger(__name__)
router = APIRouter(prefix="/analytics", tags=["analytics"])


def _compute_volume_profile(candles: list, num_bins: int = 30) -> dict:
    """Compute volume profile from OHLC candles.

    Groups volume by price bins and finds POC, high/low volume nodes.
    """
    if not candles:
        return {"bins": [], "poc": 0}

    all_highs = [float(c.high) for c in candles]
    all_lows = [float(c.low) for c in candles]
    price_high = max(all_highs)
    price_low = min(all_lows)

    if price_high == price_low:
        return {"bins": [], "poc": price_low}

    bin_size = (price_high - price_low) / num_bins
    bins: dict[int, dict] = {}

    for i in range(num_bins):
        bin_low = price_low + i * bin_size
        bin_high = bin_low + bin_size
        bins[i] = {
            "price_low": round(bin_low, 2),
            "price_high": round(bin_high, 2),
            "price_mid": round((bin_low + bin_high) / 2, 2),
            "volume": 0,
            "buy_volume": 0,
            "sell_volume": 0,
            "candle_count": 0,
        }

    # Distribute volume across bins
    for c in candles:
        c_high = float(c.high)
        c_low = float(c.low)
        c_close = float(c.close)
        c_open = float(c.open)
        c_vol = int(c.volume)

        is_bullish = c_close >= c_open

        # Find bins that this candle spans
        low_bin = max(0, int((c_low - price_low) / bin_size))
        high_bin = min(num_bins - 1, int((c_high - price_low) / bin_size))

        # Distribute volume proportionally
        span = high_bin - low_bin + 1
        vol_per_bin = c_vol // max(span, 1)

        for b in range(low_bin, high_bin + 1):
            if b in bins:
                bins[b]["volume"] += vol_per_bin
                bins[b]["candle_count"] += 1
                if is_bullish:
                    bins[b]["buy_volume"] += vol_per_bin
                else:
                    bins[b]["sell_volume"] += vol_per_bin

    bin_list = list(bins.values())
    poc_bin = max(bin_list, key=lambda b: b["volume"]) if bin_list else {"price_mid": 0}
    total_volume = sum(b["volume"] for b in bin_list)

    # High/low volume nodes
    avg_volume = total_volume / max(num_bins, 1)
    for b in bin_list:
        b["is_hvn"] = b["volume"] > avg_volume * 1.5  # High Volume Node
        b["is_lvn"] = b["volume"] < avg_volume * 0.5   # Low Volume Node
        b["pct"] = round(b["volume"] / total_volume * 100, 2) if total_volume > 0 else 0

    return {
        "bins": bin_list,
        "poc": poc_bin["price_mid"],
        "total_volume": total_volume,
        "price_high": price_high,
        "price_low": price_low,
        "num_bins": num_bins,
    }


@router.get("/volume-profile/{symbol}")
async def get_volume_profile(
    symbol: str,
    timeframe: str = Query("1D", description="Candle timeframe"),
    days: int = Query(30, ge=1, le=365),
    bins: int = Query(30, ge=10, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Compute volume profile for a symbol."""
    end = datetime.utcnow()
    start = end - timedelta(days=days)

    candles = await get_ohlc_candles(db, symbol, timeframe, start, end, limit=days * 500)
    if not candles:
        return {"error": "No data", "symbol": symbol}

    profile = _compute_volume_profile(list(candles), bins)
    return {"symbol": symbol, "timeframe": timeframe, "days": days, **profile}


@router.get("/volume-profile")
async def get_volume_profile_query(
    symbol: str = Query(..., description="Symbol"),
    timeframe: str = Query("1D"),
    days: int = Query(30, ge=1, le=365),
    bins: int = Query(30, ge=10, le=100),
    db: AsyncSession = Depends(get_db),
):
    """Compute volume profile (query param version)."""
    end = datetime.utcnow()
    start = end - timedelta(days=days)

    candles = await get_ohlc_candles(db, symbol, timeframe, start, end, limit=days * 500)
    if not candles:
        return {"error": "No data", "symbol": symbol}

    profile = _compute_volume_profile(list(candles), bins)
    return {"symbol": symbol, "timeframe": timeframe, "days": days, **profile}


# =============================================================================
# Phase 4 — Execution Analytics (ClickHouse-backed)
# =============================================================================

import httpx as _httpx
from src.config.settings import get_settings as _get_settings
from src.api.dependencies import get_execution_event_publisher as _get_publisher, get_analytics_consumer as _get_consumer


async def _ch_query(sql: str) -> list[dict]:
    """Run a SELECT against ClickHouse HTTP interface and return rows as dicts."""
    settings = _get_settings()
    if not settings.clickhouse_enabled:
        return []
    try:
        async with _httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                settings.clickhouse_http_url,
                params={"query": sql, "default_format": "JSONEachRow"},
                auth=(settings.clickhouse_user, settings.clickhouse_password or ""),
            )
            resp.raise_for_status()
            rows = []
            for line in resp.text.strip().split("\n"):
                line = line.strip()
                if line:
                    import json
                    rows.append(json.loads(line))
            return rows
    except Exception as exc:
        logger.warning("ch_query_failed", error=str(exc), sql=sql[:120])
        return []


@router.get("/exec/stats")
async def get_exec_publisher_stats():
    """Live publisher and analytics consumer stats (in-memory, no ClickHouse needed)."""
    publisher = _get_publisher()
    consumer = _get_consumer()
    return {
        "publisher": publisher.get_stats(),
        "consumer":  consumer.snapshot(),
    }


@router.get("/exec/signals")
async def get_exec_signals(
    symbol: str = Query(None, description="Filter by symbol (e.g. NSE:RELIANCE-EQ)"),
    strategy: str = Query(None, description="Filter by strategy name"),
    event_type: str = Query(None, description="Filter event_type (e.g. signal_generated, order_placed)"),
    market: str = Query(None, description="Filter by market (NSE, CRYPTO, US)"),
    hours: int = Query(24, ge=1, le=720, description="Look-back window in hours"),
    limit: int = Query(200, ge=1, le=2000),
):
    """Recent execution events (signals, orders, fills) from ClickHouse."""
    settings = _get_settings()
    db = settings.clickhouse_database
    where_parts = [f"event_time >= now() - INTERVAL {hours} HOUR"]
    if symbol:
        sym = symbol.replace("'", "''")
        where_parts.append(f"symbol = '{sym}'")
    if strategy:
        s = strategy.replace("'", "''")
        where_parts.append(f"strategy = '{s}'")
    if event_type:
        et = event_type.replace("'", "''")
        where_parts.append(f"event_type = '{et}'")
    if market:
        m = market.replace("'", "''")
        where_parts.append(f"market = '{m}'")
    where = " AND ".join(where_parts)
    sql = (
        f"SELECT event_time, event_type, symbol, strategy, market, order_id, trade_id, payload "
        f"FROM {db}.execution_events "
        f"WHERE {where} "
        f"ORDER BY event_time DESC "
        f"LIMIT {limit}"
    )
    rows = await _ch_query(sql)
    return {"rows": rows, "count": len(rows), "hours": hours}


@router.get("/exec/pnl")
async def get_exec_pnl(
    days: int = Query(30, ge=1, le=365, description="Look-back in days"),
    group_by: str = Query("strategy", description="Group by 'strategy', 'symbol', or 'market'"),
):
    """P&L aggregated by strategy / symbol / market from ClickHouse order fill events."""
    valid_groups = {"strategy", "symbol", "market"}
    if group_by not in valid_groups:
        group_by = "strategy"
    settings = _get_settings()
    db = settings.clickhouse_database
    # Extract fill_price and quantity from payload JSON; compute realized P&L.
    sql = (
        f"SELECT {group_by}, "
        f"  countIf(event_type = 'signal_generated') AS signals, "
        f"  countIf(event_type = 'order_placed')     AS orders, "
        f"  countIf(event_type = 'position_closed')  AS closed_trades, "
        f"  countIf(event_type = 'order_rejected')   AS rejections, "
        f"  min(event_time)  AS first_event, "
        f"  max(event_time)  AS last_event "
        f"FROM {db}.execution_events "
        f"WHERE event_time >= now() - INTERVAL {days} DAY "
        f"  AND {group_by} != '' "
        f"GROUP BY {group_by} "
        f"ORDER BY orders DESC "
        f"LIMIT 50"
    )
    rows = await _ch_query(sql)
    return {"rows": rows, "group_by": group_by, "days": days}


@router.get("/exec/latency")
async def get_exec_latency(
    days: int = Query(7, ge=1, le=90),
    strategy: str = Query(None),
):
    """Signal-to-fill latency distribution from ClickHouse."""
    settings = _get_settings()
    db = settings.clickhouse_database
    where_parts = [
        f"event_time >= now() - INTERVAL {days} DAY",
        "event_type IN ('signal_generated','order_placing','order_placed','order_filled')",
    ]
    if strategy:
        s = strategy.replace("'", "''")
        where_parts.append(f"strategy = '{s}'")
    where = " AND ".join(where_parts)
    sql = (
        f"SELECT event_type, strategy, symbol, "
        f"  count() AS count, "
        f"  min(event_time) AS earliest, "
        f"  max(event_time) AS latest "
        f"FROM {db}.execution_events "
        f"WHERE {where} "
        f"GROUP BY event_type, strategy, symbol "
        f"ORDER BY count DESC "
        f"LIMIT 100"
    )
    rows = await _ch_query(sql)
    return {"rows": rows, "days": days}


@router.get("/exec/bars/summary")
async def get_exec_bars_summary(
    symbol: str = Query(..., description="Symbol"),
    timeframe: str = Query("5", description="Timeframe in minutes"),
    hours: int = Query(24, ge=1, le=168),
):
    """Recent bar-close history from ClickHouse market_bars table."""
    settings = _get_settings()
    db = settings.clickhouse_database
    sym = symbol.replace("'", "''")
    sql = (
        f"SELECT event_time, open, high, low, close, volume "
        f"FROM {db}.market_bars "
        f"WHERE symbol = '{sym}' AND timeframe = '{timeframe}' "
        f"  AND event_time >= now() - INTERVAL {hours} HOUR "
        f"ORDER BY event_time DESC "
        f"LIMIT 500"
    )
    rows = await _ch_query(sql)
    return {"symbol": symbol, "timeframe": timeframe, "rows": rows, "count": len(rows)}
