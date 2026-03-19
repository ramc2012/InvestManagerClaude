"""US Stock Data Engine — Finnhub + Alpha Vantage fetcher for US equities.

Fetches daily OHLCV, live quotes, and sector ETF data using:
  - Finnhub (primary) — stock/candle endpoint, quote endpoint
  - Alpha Vantage (fallback) — TIME_SERIES_DAILY_ADJUSTED

Writes to ClickHouse with market='US' and symbol prefix 'US:'.

Pipeline pattern (same as NSE historical_engine.py):
  1. Sequential symbol ingestion with rate limiting
  2. Feature computation (reuses compute_features_for_symbol)
  3. Outcome labeling (reuses compute_outcome_labels)
"""

from __future__ import annotations

import asyncio
import time
from datetime import date, datetime, timezone
from typing import Any

import httpx

from src.analysis.fno_research.clickhouse_client import FnOClickHouseClient
from src.config.settings import get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

# ── Constants ────────────────────────────────────────────────────────────────

_US_SYMBOL_PREFIX = "US:"

_FINNHUB_BASE = "https://finnhub.io/api/v1"
_AV_BASE = "https://www.alphavantage.co/query"

_RATE_SLEEP = 0.35         # Finnhub free tier: 60 calls/min → ~1/sec; 0.35 is safe with bursts
_AV_RATE_SLEEP = 0.8       # Alpha Vantage free tier: 75 calls/min
_RETRY_DELAYS = [2.0, 5.0, 15.0]
_HTTP_TIMEOUT = httpx.Timeout(12.0, connect=6.0)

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


async def _rate_limited_sleep(min_gap: float = _RATE_SLEEP) -> None:
    """Enforce minimum gap between consecutive API calls."""
    global _LAST_REQUEST_TIME
    async with _get_rate_lock():
        now = time.monotonic()
        gap = now - _LAST_REQUEST_TIME
        if gap < min_gap:
            await asyncio.sleep(min_gap - gap)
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


# ── Helpers ──────────────────────────────────────────────────────────────────

def _ts_to_date(ts: int | float) -> str:
    """Convert epoch timestamp to YYYY-MM-DD string."""
    return datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")


def _prefixed(symbol: str) -> str:
    """Ensure symbol has the US: prefix for ClickHouse storage."""
    if symbol.startswith(_US_SYMBOL_PREFIX):
        return symbol
    return f"{_US_SYMBOL_PREFIX}{symbol}"


def _get_api_keys() -> tuple[str, str]:
    """Return (finnhub_key, alphavantage_key) from settings."""
    s = get_settings()
    return (
        str(s.finnhub_api_key or "").strip(),
        str(s.alphavantage_api_key or "").strip(),
    )


# ── Finnhub fetch ────────────────────────────────────────────────────────────

async def _fetch_finnhub_daily(symbol: str, years: int = 10) -> list[list]:
    """Fetch daily OHLCV from Finnhub stock/candle endpoint.

    Returns list of [timestamp, open, high, low, close, volume], oldest-first.
    """
    fh_key, _ = _get_api_keys()
    if not fh_key:
        return []

    now_utc = datetime.now(tz=timezone.utc)
    end_ts = int(now_utc.timestamp())
    start_ts = end_ts - (years * 365 * 24 * 3600)

    for attempt, delay in enumerate([0.0] + _RETRY_DELAYS):
        if delay:
            await asyncio.sleep(delay)
        await _rate_limited_sleep()

        try:
            async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as http:
                resp = await http.get(
                    f"{_FINNHUB_BASE}/stock/candle",
                    params={
                        "symbol": symbol,
                        "resolution": "D",
                        "from": start_ts,
                        "to": end_ts,
                        "token": fh_key,
                    },
                )

            if resp.status_code == 429:
                logger.warning("finnhub_rate_limited", symbol=symbol, attempt=attempt)
                continue
            if resp.status_code >= 400:
                logger.warning("finnhub_http_error", symbol=symbol, status=resp.status_code)
                if attempt < len(_RETRY_DELAYS):
                    continue
                return []

            payload = resp.json()
            if not isinstance(payload, dict) or payload.get("s") != "ok":
                logger.debug("finnhub_no_data", symbol=symbol, status=payload.get("s"))
                return []

            timestamps = payload.get("t", []) or []
            opens = payload.get("o", []) or []
            highs = payload.get("h", []) or []
            lows = payload.get("l", []) or []
            closes = payload.get("c", []) or []
            volumes = payload.get("v", []) or []

            candles: list[list] = []
            for idx, ts in enumerate(timestamps):
                if idx >= len(opens) or idx >= len(closes):
                    continue
                o, h, l, c = opens[idx], highs[idx], lows[idx], closes[idx]
                if o is None or c is None:
                    continue
                vol = volumes[idx] if idx < len(volumes) and volumes[idx] is not None else 0
                candles.append([int(ts), float(o), float(h or max(o, c)), float(l or min(o, c)), float(c), int(vol)])

            candles.sort(key=lambda x: x[0])
            if candles:
                logger.debug("finnhub_ok", symbol=symbol, bars=len(candles))
            return candles

        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            logger.warning("finnhub_network_error", symbol=symbol, attempt=attempt, error=str(exc)[:120])
            if attempt < len(_RETRY_DELAYS):
                continue
            return []
        except Exception as exc:
            logger.error("finnhub_unexpected_error", symbol=symbol, error=str(exc)[:200])
            return []

    return []


# ── Alpha Vantage fetch (fallback) ───────────────────────────────────────────

async def _fetch_alphavantage_daily(symbol: str) -> list[list]:
    """Fetch daily OHLCV from Alpha Vantage TIME_SERIES_DAILY (free tier).

    Returns list of [timestamp, open, high, low, close, volume], oldest-first.
    """
    _, av_key = _get_api_keys()
    if not av_key:
        return []

    await _rate_limited_sleep(min_gap=_AV_RATE_SLEEP)

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(20.0, connect=8.0)) as http:
            resp = await http.get(
                _AV_BASE,
                params={
                    "function": "TIME_SERIES_DAILY",
                    "symbol": symbol,
                    "outputsize": "compact",  # free tier; returns ~100 days
                    "apikey": av_key,
                },
            )
        if resp.status_code >= 400:
            logger.warning("av_http_error", symbol=symbol, status=resp.status_code)
            return []

        payload = resp.json()
        if not isinstance(payload, dict):
            return []

        # Check for error / rate-limit note
        if payload.get("Error Message") or payload.get("Note") or payload.get("Information"):
            msg = str(payload.get("Error Message") or payload.get("Note") or payload.get("Information"))[:120]
            logger.warning("av_api_error", symbol=symbol, msg=msg)
            return []

        series = payload.get("Time Series (Daily)")
        if not isinstance(series, dict) or not series:
            return []

        candles: list[list] = []
        for date_str, row in series.items():
            if not isinstance(row, dict):
                continue
            try:
                ts = int(datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
                candles.append([
                    ts,
                    float(row["1. open"]),
                    float(row["2. high"]),
                    float(row["3. low"]),
                    float(row["4. close"]),
                    int(float(row.get("5. volume") or 0)),
                ])
            except (KeyError, ValueError):
                continue

        candles.sort(key=lambda x: x[0])
        if candles:
            logger.debug("av_ok", symbol=symbol, bars=len(candles))
        return candles

    except Exception as exc:
        logger.warning("av_fetch_error", symbol=symbol, error=str(exc)[:200])
        return []


# ── NASDAQ API fetch (free, no API key needed) ──────────────────────────────

_NASDAQ_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; InvestManager/1.0)",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://www.nasdaq.com/",
}
_US_ETF_TICKERS = {
    "SPY", "QQQ", "IWM", "DIA",
    "XLK", "XLF", "XLV", "XLE", "XLI", "XLP", "XLY", "XLU", "XLRE", "XLB", "XLC",
}


async def _fetch_nasdaq_daily(symbol: str, years: int = 10) -> list[list]:
    """Fetch daily OHLCV from NASDAQ historical API (free, no key required).

    Returns list of [timestamp, open, high, low, close, volume], oldest-first.
    """
    await _rate_limited_sleep(min_gap=0.5)

    assetclass = "etf" if symbol in _US_ETF_TICKERS else "stocks"
    to_date = date.today()
    from_date = date(to_date.year - years, to_date.month, to_date.day)

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=8.0), headers=_NASDAQ_HEADERS) as http:
            resp = await http.get(
                f"https://api.nasdaq.com/api/quote/{symbol}/historical",
                params={
                    "assetclass": assetclass,
                    "fromdate": from_date.strftime("%Y-%m-%d"),
                    "todate": to_date.strftime("%Y-%m-%d"),
                    "limit": 9999,
                },
            )

        if resp.status_code >= 400:
            # Try alternate asset class
            if assetclass == "stocks":
                await _rate_limited_sleep(min_gap=0.5)
                async with httpx.AsyncClient(timeout=httpx.Timeout(15.0, connect=8.0), headers=_NASDAQ_HEADERS) as http:
                    resp = await http.get(
                        f"https://api.nasdaq.com/api/quote/{symbol}/historical",
                        params={
                            "assetclass": "etf",
                            "fromdate": from_date.strftime("%Y-%m-%d"),
                            "todate": to_date.strftime("%Y-%m-%d"),
                            "limit": 9999,
                        },
                    )
                if resp.status_code >= 400:
                    logger.warning("nasdaq_http_error", symbol=symbol, status=resp.status_code)
                    return []
            else:
                logger.warning("nasdaq_http_error", symbol=symbol, status=resp.status_code)
                return []

        payload = resp.json()
        data = payload.get("data", {}) if isinstance(payload, dict) else {}
        trades_table = data.get("tradesTable", {}) if isinstance(data, dict) else {}
        history_rows = trades_table.get("rows", []) if isinstance(trades_table, dict) else []

        if not history_rows:
            logger.debug("nasdaq_empty", symbol=symbol)
            return []

        candles: list[list] = []
        for row in reversed(history_rows):  # reversed = oldest-first
            if not isinstance(row, dict):
                continue
            try:
                date_str = str(row.get("date", ""))
                # NASDAQ date format: "03/15/2024" or "2024-03-15"
                for fmt in ("%m/%d/%Y", "%Y-%m-%d"):
                    try:
                        dt = datetime.strptime(date_str, fmt).replace(tzinfo=timezone.utc)
                        break
                    except ValueError:
                        continue
                else:
                    continue

                ts = int(dt.timestamp())
                o = float(str(row.get("open", "0")).replace("$", "").replace(",", ""))
                h = float(str(row.get("high", "0")).replace("$", "").replace(",", ""))
                l = float(str(row.get("low", "0")).replace("$", "").replace(",", ""))
                c = float(str(row.get("close", "0")).replace("$", "").replace(",", ""))
                v = int(float(str(row.get("volume", "0")).replace(",", "")))

                if c <= 0:
                    continue
                candles.append([ts, o, h, l, c, v])
            except (TypeError, ValueError):
                continue

        candles.sort(key=lambda x: x[0])
        if candles:
            logger.debug("nasdaq_ok", symbol=symbol, bars=len(candles))
        return candles

    except Exception as exc:
        logger.warning("nasdaq_fetch_error", symbol=symbol, error=str(exc)[:200])
        return []


# ── Core fetch: Finnhub → Alpha Vantage fallback ────────────────────────────

async def fetch_us_daily_ohlcv(symbol: str, years: int = 10) -> list[list]:
    """Fetch daily OHLCV for a US stock.

    Cascade: Finnhub → Alpha Vantage → NASDAQ API.

    Returns list of [timestamp, open, high, low, close, volume], oldest-first.
    """
    # 1. Try Finnhub (fast, but candle endpoint may need paid plan)
    candles = await _fetch_finnhub_daily(symbol, years=years)
    if candles:
        return candles

    # 2. Try Alpha Vantage (free tier: 25 calls/day)
    candles = await _fetch_alphavantage_daily(symbol)
    if candles:
        cutoff = int(datetime.now(tz=timezone.utc).timestamp()) - (years * 365 * 24 * 3600)
        candles = [c for c in candles if c[0] >= cutoff]
        if candles:
            return candles

    # 3. Fallback to NASDAQ API (free, no key needed, good for US stocks)
    candles = await _fetch_nasdaq_daily(symbol, years=years)
    return candles


# ── Live quote: Finnhub /quote endpoint ──────────────────────────────────────

async def fetch_us_live_quote(symbols: list[str]) -> dict[str, dict]:
    """Fetch latest price data for multiple US symbols via Finnhub /quote.

    Returns dict of symbol -> {price, change, change_pct, volume, name}.
    """
    if not symbols:
        return {}

    fh_key, _ = _get_api_keys()
    if not fh_key:
        logger.warning("us_quote_no_finnhub_key")
        return {}

    out: dict[str, dict] = {}

    async def _fetch_one(http: httpx.AsyncClient, sym: str) -> None:
        await _rate_limited_sleep()
        try:
            resp = await http.get(
                f"{_FINNHUB_BASE}/quote",
                params={"symbol": sym, "token": fh_key},
            )
            if resp.status_code >= 400:
                return
            p = resp.json()
            if not isinstance(p, dict):
                return
            price = p.get("c")  # current price
            if not price or float(price) <= 0:
                return
            prev_close = float(p.get("pc") or price)
            change = float(price) - prev_close
            change_pct = (change / prev_close * 100) if prev_close else 0
            out[sym] = {
                "price": round(float(price), 2),
                "change": round(change, 2),
                "change_pct": round(change_pct, 2),
                "volume": 0,  # Finnhub /quote doesn't return volume
                "name": sym,
            }
        except Exception:
            pass

    # Fetch sequentially with rate limiting (Finnhub 60 calls/min on free tier)
    async with httpx.AsyncClient(timeout=_HTTP_TIMEOUT) as http:
        for sym in symbols:
            await _fetch_one(http, sym)

    logger.debug("us_quote_ok", requested=len(symbols), received=len(out))
    return out


# ── Sector indices and benchmark helpers ─────────────────────────────────────

async def fetch_us_sector_indices() -> dict[str, dict]:
    """Fetch current prices for major US sector ETFs (XLK, XLF, XLV, etc.)."""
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
    """Fetch SPY daily OHLCV for benchmarking."""
    years = max(1, days // 252 + 1)
    candles = await fetch_us_daily_ohlcv("SPY", years=years)
    if candles:
        return candles[-days:]
    return []


# ── Ingestion pipeline ───────────────────────────────────────────────────────

async def run_us_ingestion(
    ch: FnOClickHouseClient,
    symbols: list[str],
    progress_cb: Any | None = None,
) -> dict:
    """Ingest daily OHLCV for a list of US symbols into ClickHouse.

    Sequential processing with rate limiting.
    Symbols stored with "US:" prefix to distinguish from NSE data.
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
            await ch.upsert_ohlcv(ohlcv_rows, market="US")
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
            rows = await ch.get_ohlcv(prefixed_sym, "2015-01-01", date.today().isoformat(), market="US")
            if len(rows) < 70:
                logger.debug("us_compute_skip", symbol=prefixed_sym, bars=len(rows))
                continue

            # Convert to candle list [[ts, o, h, l, c, v]]
            candles: list[list] = []
            for r in rows:
                d = r["trade_date"]
                ts = int(datetime.strptime(str(d), "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())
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
            feat_start = int(datetime(datetime.now().year - 5, 1, 1, tzinfo=timezone.utc).timestamp())

            feats = await loop.run_in_executor(
                None, compute_features_for_symbol, prefixed_sym, candles, 10, feat_start
            )
            labels = await loop.run_in_executor(
                None, compute_outcome_labels, prefixed_sym, candles, feats
            )

            # Write features in batches
            batch_size = 500
            for i in range(0, len(feats), batch_size):
                await ch.upsert_features(feats[i: i + batch_size], market="US")
            for i in range(0, len(labels), batch_size):
                await ch.upsert_outcomes(labels[i: i + batch_size], market="US")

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
