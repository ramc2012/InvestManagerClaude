"""US Stock Data Engine — Yahoo Finance fetcher for US equities.

Fetches daily OHLCV, live quotes, and sector ETF data from Yahoo Finance,
writes to the same ClickHouse tables as the NSE engine with a "US:" symbol
prefix to distinguish markets.

Follows the same ingestion/pipeline pattern as historical_engine.py:
  1. Sequential symbol ingestion with rate limiting
  2. Feature computation (reuses compute_features_for_symbol)
  3. Outcome labeling (reuses compute_outcome_labels)
"""

from __future__ import annotations

import asyncio
import time
from datetime import date, datetime
from typing import Any

import httpx

from src.analysis.fno_research.clickhouse_client import FnOClickHouseClient
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

_US_SYMBOL_PREFIX = "US:"

_YAHOO_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://finance.yahoo.com/",
}

_YAHOO_CHART_BASE = "https://query1.finance.yahoo.com/v8/finance/chart"
_YAHOO_QUOTE_BASE = "https://query1.finance.yahoo.com/v7/finance/quote"

_RATE_SLEEP = 1.0          # seconds between Yahoo API calls
_RETRY_DELAYS = [3.0, 8.0, 20.0]
_HTTP_TIMEOUT = httpx.Timeout(15.0, connect=8.0)

# Sector SPDR ETFs — major S&P 500 sector proxies
_SECTOR_ETFS: dict[str, str] = {
    "XLK": "Technology",
    "XLF": "Financials",
    "XLV": "Health Care",
    "XLE": "Energy",
    "XLI": "Industrials",
    "XLP": "Consumer Staples",
    "XLY": "Consumer Discretionary",
    "XLU": "Utilities",
    "XLRE": "Real Estate",
    "XLB": "Materials",
    "XLC": "Communication Services",
}

# ── Rate limiting ────────────────────────────────────────────────────────────

_LAST_REQUEST_TIME: float = 0.0
_RATE_LOCK: asyncio.Lock | None = None


def _get_rate_lock() -> asyncio.Lock:
    global _RATE_LOCK
    if _RATE_LOCK is None:
        _RATE_LOCK = asyncio.Lock()
    return _RATE_LOCK


async def _rate_limited_sleep() -> None:
    """Enforce _RATE_SLEEP seconds between consecutive Yahoo API calls."""
    global _LAST_REQUEST_TIME
    async with _get_rate_lock():
        now = time.monotonic()
        gap = now - _LAST_REQUEST_TIME
        if gap < _RATE_SLEEP:
            await asyncio.sleep(_RATE_SLEEP - gap)
        _LAST_REQUEST_TIME = time.monotonic()


# ── Live progress tracking (same pattern as NSE historical_engine) ───────────

_US_PIPELINE_LIVE: dict = {
    "phase":            "idle",
    "ingest_done":      0,
    "ingest_failed":    0,
    "ingest_total":     0,
    "ingest_current":   "",
    "ingest_bars":      0,
    "compute_done":     0,
    "compute_total":    0,
    "compute_errors":   0,
    "compute_feat_rows": 0,
    "compute_label_rows": 0,
}


def get_us_pipeline_live_progress() -> dict:
    """Return a snapshot of US pipeline progress (safe to call any time)."""
    return dict(_US_PIPELINE_LIVE)


def _reset_us_pipeline_live(total: int) -> None:
    _US_PIPELINE_LIVE.update({
        "phase":            "ingest",
        "ingest_done":      0,
        "ingest_failed":    0,
        "ingest_total":     total,
        "ingest_current":   "",
        "ingest_bars":      0,
        "compute_done":     0,
        "compute_total":    0,
        "compute_errors":   0,
        "compute_feat_rows": 0,
        "compute_label_rows": 0,
    })


# ── Yahoo Finance response parsing ──────────────────────────────────────────

def _parse_yahoo_chart(payload: dict) -> list[list]:
    """Parse Yahoo v8 chart response into [[timestamp, o, h, l, c, v], ...].

    Returns empty list on any parsing failure.
    """
    chart = payload.get("chart", {}) if isinstance(payload, dict) else {}
    results = chart.get("result", []) if isinstance(chart, dict) else []
    if not (results and isinstance(results[0], dict)):
        return []

    result = results[0]
    timestamps = result.get("timestamp", []) or []
    quote_rows = (result.get("indicators", {}) or {}).get("quote", []) or []
    if not (quote_rows and isinstance(quote_rows[0], dict)):
        return []

    quote = quote_rows[0]
    opens = quote.get("open", []) or []
    highs = quote.get("high", []) or []
    lows = quote.get("low", []) or []
    closes = quote.get("close", []) or []
    volumes = quote.get("volume", []) or []

    candles: list[list] = []
    for idx, ts in enumerate(timestamps):
        if idx >= len(opens) or idx >= len(closes):
            continue
        o = opens[idx]
        h = highs[idx] if idx < len(highs) else None
        l = lows[idx] if idx < len(lows) else None
        c = closes[idx]
        if o is None or c is None:
            continue
        # Some candles may have None high/low — fall back to open/close
        if h is None:
            h = max(o, c)
        if l is None:
            l = min(o, c)
        vol = volumes[idx] if idx < len(volumes) and volumes[idx] is not None else 0
        candles.append([int(ts), float(o), float(h), float(l), float(c), int(vol)])

    return candles


def _ts_to_date(ts: int | float) -> str:
    """Convert epoch timestamp to YYYY-MM-DD string."""
    return datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")


def _prefixed(symbol: str) -> str:
    """Ensure symbol has the US: prefix for ClickHouse storage."""
    if symbol.startswith(_US_SYMBOL_PREFIX):
        return symbol
    return f"{_US_SYMBOL_PREFIX}{symbol}"


# ── Core fetch functions ─────────────────────────────────────────────────────

async def fetch_us_daily_ohlcv(symbol: str, years: int = 10) -> list[list]:
    """Fetch daily OHLCV for a US stock from Yahoo Finance.

    Args:
        symbol: Ticker symbol (e.g. "AAPL", "MSFT").
        years: Number of years of history to fetch (max ~20).

    Returns:
        List of [timestamp, open, high, low, close, volume] candles,
        sorted oldest-first. Empty list on failure.
    """
    url = f"{_YAHOO_CHART_BASE}/{symbol}"
    params = {"interval": "1d", "range": f"{years}y"}

    for attempt, delay in enumerate([0.0] + _RETRY_DELAYS):
        if delay:
            logger.info(
                "us_fetch_retry",
                symbol=symbol, attempt=attempt, wait_s=delay,
            )
            await asyncio.sleep(delay)

        await _rate_limited_sleep()

        try:
            async with httpx.AsyncClient(
                timeout=_HTTP_TIMEOUT, headers=_YAHOO_HEADERS
            ) as http:
                resp = await http.get(url, params=params)

            if resp.status_code == 429:
                logger.warning(
                    "us_fetch_rate_limited",
                    symbol=symbol, attempt=attempt,
                )
                continue

            if resp.status_code >= 400:
                logger.warning(
                    "us_fetch_http_error",
                    symbol=symbol, status=resp.status_code,
                    body=resp.text[:200],
                )
                if attempt < len(_RETRY_DELAYS):
                    continue
                return []

            payload = resp.json()
            candles = _parse_yahoo_chart(payload)
            if candles:
                candles.sort(key=lambda c: c[0])
                logger.debug(
                    "us_fetch_ok",
                    symbol=symbol, bars=len(candles),
                    first=_ts_to_date(candles[0][0]),
                    last=_ts_to_date(candles[-1][0]),
                )
            else:
                logger.warning("us_fetch_empty", symbol=symbol)
            return candles

        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.warning(
                "us_fetch_network_error",
                symbol=symbol, attempt=attempt, error=str(exc)[:120],
            )
            if attempt < len(_RETRY_DELAYS):
                continue
            return []
        except Exception as exc:
            logger.error(
                "us_fetch_unexpected_error",
                symbol=symbol, error=str(exc)[:200],
            )
            return []

    return []


async def fetch_us_live_quote(symbols: list[str]) -> dict[str, dict]:
    """Batch fetch latest price data for multiple US symbols.

    Uses Yahoo v7 quote endpoint which supports comma-separated tickers.

    Args:
        symbols: List of ticker symbols (e.g. ["AAPL", "MSFT", "GOOGL"]).

    Returns:
        Dict of symbol -> {price, change, change_pct, volume, name}.
        Missing/failed symbols are omitted from the result.
    """
    if not symbols:
        return {}

    await _rate_limited_sleep()

    try:
        async with httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT, headers=_YAHOO_HEADERS
        ) as http:
            resp = await http.get(
                _YAHOO_QUOTE_BASE,
                params={"symbols": ",".join(symbols)},
            )

        if resp.status_code >= 400:
            logger.warning(
                "us_quote_http_error",
                status=resp.status_code,
                symbols=symbols[:5],
            )
            return {}

        payload = resp.json()
        rows = (
            payload.get("quoteResponse", {}).get("result", [])
            if isinstance(payload, dict)
            else []
        )

        out: dict[str, dict] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            sym = str(row.get("symbol", "")).strip().upper()
            if not sym:
                continue

            price = row.get("regularMarketPrice")
            if price is None:
                continue

            out[sym] = {
                "price": float(price),
                "change": float(row.get("regularMarketChange") or 0.0),
                "change_pct": float(row.get("regularMarketChangePercent") or 0.0),
                "volume": int(row.get("regularMarketVolume") or 0),
                "name": str(row.get("shortName") or sym),
            }

        logger.debug("us_quote_ok", requested=len(symbols), received=len(out))
        return out

    except (httpx.TimeoutException, httpx.NetworkError) as exc:
        logger.warning(
            "us_quote_network_error",
            error=str(exc)[:120],
            symbols=symbols[:5],
        )
        return {}
    except Exception as exc:
        logger.error(
            "us_quote_unexpected_error",
            error=str(exc)[:200],
        )
        return {}


# ── Sector indices and benchmark helpers ─────────────────────────────────────

async def fetch_us_sector_indices() -> dict[str, dict]:
    """Fetch current prices for major US sector ETFs (XLK, XLF, XLV, etc.).

    Returns:
        Dict of ETF ticker -> {price, change, change_pct, volume, sector_name}.
    """
    etf_symbols = list(_SECTOR_ETFS.keys())
    quotes = await fetch_us_live_quote(etf_symbols)

    result: dict[str, dict] = {}
    for sym, data in quotes.items():
        sector_name = _SECTOR_ETFS.get(sym, "Unknown")
        result[sym] = {
            **data,
            "sector_name": sector_name,
        }

    logger.debug("us_sector_indices_ok", fetched=len(result), total=len(etf_symbols))
    return result


async def fetch_spy_benchmark(days: int = 65) -> list[list]:
    """Fetch SPY daily OHLCV for benchmarking (default ~3 months).

    Args:
        days: Approximate number of trading days to fetch.

    Returns:
        List of [timestamp, open, high, low, close, volume] candles,
        sorted oldest-first. Empty list on failure.
    """
    # Map days to Yahoo range parameter
    if days <= 30:
        range_str = "1mo"
    elif days <= 65:
        range_str = "3mo"
    elif days <= 130:
        range_str = "6mo"
    elif days <= 260:
        range_str = "1y"
    else:
        range_str = "2y"

    await _rate_limited_sleep()

    try:
        async with httpx.AsyncClient(
            timeout=_HTTP_TIMEOUT, headers=_YAHOO_HEADERS
        ) as http:
            resp = await http.get(
                f"{_YAHOO_CHART_BASE}/SPY",
                params={"interval": "1d", "range": range_str},
            )

        if resp.status_code >= 400:
            logger.warning("us_spy_fetch_error", status=resp.status_code)
            return []

        candles = _parse_yahoo_chart(resp.json())
        candles.sort(key=lambda c: c[0])
        logger.debug("us_spy_fetch_ok", bars=len(candles))
        return candles

    except Exception as exc:
        logger.warning("us_spy_fetch_failed", error=str(exc)[:120])
        return []


# ── Ingestion pipeline ───────────────────────────────────────────────────────

async def run_us_ingestion(
    ch: FnOClickHouseClient,
    symbols: list[str],
    progress_cb: Any | None = None,
) -> dict:
    """Ingest daily OHLCV for a list of US symbols into ClickHouse.

    Sequential processing with rate limiting (1s between calls).
    Symbols are stored with the "US:" prefix to distinguish from NSE data.

    Args:
        ch: ClickHouse client (already started).
        symbols: List of US tickers (e.g. ["AAPL", "MSFT"]).
        progress_cb: Optional callback(done_count, total, current_symbol).

    Returns:
        Summary dict with done/failed counts and total bars written.
    """
    total = len(symbols)
    done_count = 0
    failed_count = 0
    total_bars = 0

    _US_PIPELINE_LIVE["ingest_total"] = total
    _US_PIPELINE_LIVE["ingest_done"] = 0
    _US_PIPELINE_LIVE["ingest_failed"] = 0
    _US_PIPELINE_LIVE["ingest_bars"] = 0

    for i, symbol in enumerate(symbols):
        _US_PIPELINE_LIVE["ingest_current"] = symbol
        logger.info("us_ingest_start", symbol=symbol, progress=f"{i+1}/{total}")

        candles = await fetch_us_daily_ohlcv(symbol, years=10)

        if not candles:
            failed_count += 1
            _US_PIPELINE_LIVE["ingest_failed"] += 1
            logger.warning("us_ingest_no_data", symbol=symbol)
            if progress_cb:
                progress_cb(i + 1, total, symbol)
            continue

        # Deduplicate by timestamp
        seen: set[int] = set()
        deduped: list[list] = []
        for c in candles:
            ts = c[0]
            if ts not in seen:
                seen.add(ts)
                deduped.append(c)
        deduped.sort(key=lambda c: c[0])

        # Write OHLCV to ClickHouse with US: prefix
        prefixed_sym = _prefixed(symbol)
        ohlcv_rows = [
            {
                "symbol":     prefixed_sym,
                "trade_date": _ts_to_date(c[0]),
                "open":       float(c[1]),
                "high":       float(c[2]),
                "low":        float(c[3]),
                "close":      float(c[4]),
                "volume":     int(c[5]),
            }
            for c in deduped
        ]
        try:
            await ch.upsert_ohlcv(ohlcv_rows)
            done_count += 1
            total_bars += len(ohlcv_rows)
            _US_PIPELINE_LIVE["ingest_done"] += 1
            _US_PIPELINE_LIVE["ingest_bars"] += len(ohlcv_rows)
            logger.info(
                "us_ingest_ok",
                symbol=symbol, bars=len(ohlcv_rows),
                first=ohlcv_rows[0]["trade_date"],
                last=ohlcv_rows[-1]["trade_date"],
            )
        except Exception as exc:
            failed_count += 1
            _US_PIPELINE_LIVE["ingest_failed"] += 1
            logger.error(
                "us_ingest_write_failed",
                symbol=symbol, error=str(exc)[:200],
            )

        if progress_cb:
            progress_cb(i + 1, total, symbol)

    _US_PIPELINE_LIVE["ingest_current"] = ""

    summary = {
        "symbols_done":   done_count,
        "symbols_failed": failed_count,
        "total_bars":     total_bars,
    }
    logger.info("us_ingest_complete", **summary)
    return summary


# ── Full pipeline: ingest -> features -> outcomes ────────────────────────────

_US_INGEST_LOCK: asyncio.Lock | None = None


def _get_us_ingest_lock() -> asyncio.Lock:
    global _US_INGEST_LOCK
    if _US_INGEST_LOCK is None:
        _US_INGEST_LOCK = asyncio.Lock()
    return _US_INGEST_LOCK


async def run_us_pipeline(
    ch: FnOClickHouseClient,
    symbols: list[str],
) -> dict:
    """Full US data pipeline: ingest -> compute features -> compute outcomes.

    Only one pipeline can run at a time (singleton lock).

    Args:
        ch: ClickHouse client (already started).
        symbols: List of US tickers to process.

    Returns:
        Combined result dict with ingest and compute summaries.
    """
    lock = _get_us_ingest_lock()
    if lock.locked():
        logger.warning("us_pipeline_already_running")
        return {"error": "US pipeline already running from a previous trigger."}

    async with lock:
        return await _run_us_pipeline_under_lock(ch, symbols)


async def _run_us_pipeline_under_lock(
    ch: FnOClickHouseClient,
    symbols: list[str],
) -> dict:
    """Inner pipeline logic — always called under the singleton lock."""
    from src.analysis.fno_research.historical_engine import (
        compute_features_for_symbol,
        compute_outcome_labels,
    )

    _reset_us_pipeline_live(total=len(symbols))

    logger.info("us_pipeline_start", total_symbols=len(symbols))

    # ── Phase 1: Ingest all symbols ──────────────────────────────────────
    _US_PIPELINE_LIVE["phase"] = "ingest"
    ingest_result = await run_us_ingestion(ch, symbols)

    if ingest_result.get("symbols_done", 0) == 0:
        _US_PIPELINE_LIVE["phase"] = "error"
        logger.error("us_pipeline_no_data_ingested")
        return {"ingest": ingest_result, "compute": {"error": "No data ingested"}}

    # Reconnect — pooled connections may go stale during long ingestion
    await ch.reconnect()

    # ── Phase 2: Compute features ────────────────────────────────────────
    _US_PIPELINE_LIVE["phase"] = "compute"
    logger.info("us_pipeline_compute_start")

    feat_total = 0
    label_total = 0
    compute_done = 0
    compute_errors = 0
    compute_symbols = [_prefixed(s) for s in symbols]
    _US_PIPELINE_LIVE["compute_total"] = len(compute_symbols)

    for prefixed_sym in compute_symbols:
        try:
            rows = await ch.get_ohlcv(prefixed_sym, "2015-01-01", date.today().isoformat())
            if len(rows) < 70:
                logger.debug("us_compute_skip", symbol=prefixed_sym, bars=len(rows))
                continue

            # Convert to candle list [[ts, o, h, l, c, v]]
            candles: list[list] = []
            for r in rows:
                d = r["trade_date"]
                ts = int(datetime.strptime(str(d), "%Y-%m-%d").timestamp())
                candles.append([
                    ts,
                    float(r["open"]),
                    float(r["high"]),
                    float(r["low"]),
                    float(r["close"]),
                    int(r["volume"]),
                ])

            # Run CPU-bound computation in thread pool
            loop = asyncio.get_running_loop()
            feat_start = int(datetime(datetime.now().year - 5, 1, 1).timestamp())

            feats = await loop.run_in_executor(
                None, compute_features_for_symbol, prefixed_sym, candles, 10, feat_start
            )
            labels = await loop.run_in_executor(
                None, compute_outcome_labels, prefixed_sym, candles, feats
            )

            # Write features in batches
            batch_size = 500
            for i in range(0, len(feats), batch_size):
                await ch.upsert_features(feats[i: i + batch_size])
            for i in range(0, len(labels), batch_size):
                await ch.upsert_outcomes(labels[i: i + batch_size])

            feat_total += len(feats)
            label_total += len(labels)
            compute_done += 1
            _US_PIPELINE_LIVE["compute_done"] = compute_done
            _US_PIPELINE_LIVE["compute_feat_rows"] = feat_total
            _US_PIPELINE_LIVE["compute_label_rows"] = label_total

            logger.debug(
                "us_compute_ok",
                symbol=prefixed_sym, feats=len(feats), labels=len(labels),
            )
        except Exception as exc:
            compute_errors += 1
            _US_PIPELINE_LIVE["compute_errors"] = compute_errors
            logger.error(
                "us_compute_error",
                symbol=prefixed_sym, error=str(exc)[:200],
            )

    # ── Phase 3: Done ────────────────────────────────────────────────────
    _US_PIPELINE_LIVE["phase"] = "done"

    compute_result = {
        "symbols_processed": compute_done,
        "symbols_errors":    compute_errors,
        "feature_rows":      feat_total,
        "outcome_rows":      label_total,
    }

    logger.info("us_pipeline_complete", ingest=ingest_result, compute=compute_result)
    return {
        "ingest":  ingest_result,
        "compute": compute_result,
    }
