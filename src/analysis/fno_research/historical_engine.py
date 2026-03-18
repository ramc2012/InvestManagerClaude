"""FnO Historical Ingestion & Feature Engine.

Orchestrates:
  1. Chunked 10-year daily OHLCV fetch from Fyers (year-by-year to respect
     API limits) for all 209 equity symbols + sector index proxies.
  2. Writes raw OHLCV to ClickHouse fno_daily_ohlcv.
  3. Computes 15 technical indicators per symbol-date (pure pandas/numpy,
     no external TA lib required).
  4. Builds approximate weekly/monthly Market Profile levels from OHLCV.
  5. Derives the same 7-factor composite + lane scores as the live engine.
  6. Labels forward outcomes (ret_1d..ret_15d, MFE, MAE, move buckets).
  7. Persists features → fno_historical_features,
              outcomes → fno_outcome_labels.

Progress is tracked in fno_ingest_progress so the job is resumable.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from typing import Any

from src.analysis.fno_research.clickhouse_client import FnOClickHouseClient
import math

from src.analysis.fno_research.ranking_engine import (
    _atr, _ema, _adx, _bollinger_width, _profile_levels,
    _sma, _std_list,
)
from src.config.fno_constants import EQUITY_FNO, SECTORS, get_instrument
from src.config.market_hours import IST
from src.utils.logger import get_logger

logger = get_logger(__name__)

_CONCURRENCY   = 1    # fully sequential — safest under Fyers rate limit
_CHUNK_YEARS   = 1    # fetch 1 year per Fyers call
_START_YEAR    = 2015 # 10 years back from 2025
_RATE_SLEEP    = 1.2  # seconds between every Fyers API call (~0.8 req/s)
_RETRY_DELAYS  = [5.0, 15.0, 30.0]  # back-off on 429 (seconds)
_MAX_AUTO_RETRY_PASSES = 3  # auto-retry partial symbols this many times

# Global singleton lock — prevents multiple concurrent ingestion runs
# (e.g. user clicking the button multiple times)
_INGEST_LOCK: asyncio.Lock | None = None

# Unified live progress — updated in real time by the pipeline so the status
# endpoint never needs to query ClickHouse while work is in progress.
_PIPELINE_LIVE: dict = {
    "phase":            "idle",   # idle / ingest / compute / done / error
    "ingest_done":      0,
    "ingest_partial":   0,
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

_COMPUTE_BATCH_SIZE = 25  # kick off feature compute every N ingested symbols


def get_pipeline_live_progress() -> dict:
    """Return a snapshot of pipeline progress (safe to call any time)."""
    return dict(_PIPELINE_LIVE)


def _reset_pipeline_live(total: int = 209) -> None:
    _PIPELINE_LIVE.update({
        "phase":            "ingest",
        "ingest_done":      0,
        "ingest_partial":   0,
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

def _get_ingest_lock() -> asyncio.Lock:
    global _INGEST_LOCK
    if _INGEST_LOCK is None:
        _INGEST_LOCK = asyncio.Lock()
    return _INGEST_LOCK

# Global rate limiter — enforces minimum gap between any two Fyers calls
_LAST_REQUEST_TIME: float = 0.0
_RATE_LOCK: asyncio.Lock | None = None

def _get_rate_lock() -> asyncio.Lock:
    global _RATE_LOCK
    if _RATE_LOCK is None:
        _RATE_LOCK = asyncio.Lock()
    return _RATE_LOCK

async def _rate_limited_sleep() -> None:
    """Enforce _RATE_SLEEP seconds between consecutive Fyers API calls."""
    global _LAST_REQUEST_TIME
    import time
    async with _get_rate_lock():
        now = time.monotonic()
        gap = now - _LAST_REQUEST_TIME
        if gap < _RATE_SLEEP:
            await asyncio.sleep(_RATE_SLEEP - gap)
        _LAST_REQUEST_TIME = time.monotonic()


# ─── Fyers fetch helpers ─────────────────────────────────────────────────────

async def _fetch_year_chunk(
    fyers: Any,
    symbol: str,
    year: int,
) -> list[list]:
    """Fetch daily OHLCV for one calendar year from Fyers.

    Retries up to 3 times with exponential back-off on 429 rate-limit errors.
    """
    from_dt   = f"{year}-01-01"
    to_dt     = f"{year}-12-31"
    fyers_sym = f"NSE:{symbol}-EQ"

    for attempt, delay in enumerate([0.0] + _RETRY_DELAYS):
        if delay:
            logger.info(
                "hist_fetch_retry",
                symbol=symbol, year=year,
                attempt=attempt, wait_s=delay,
            )
            await asyncio.sleep(delay)

        # Global rate limiter — ensures minimum gap between all Fyers calls
        await _rate_limited_sleep()

        try:
            _sym, _from, _to = fyers_sym, from_dt, to_dt
            resp = await asyncio.get_running_loop().run_in_executor(
                None,
                lambda: fyers.get_history(
                    symbol=_sym,
                    resolution="D",
                    date_format="1",
                    range_from=_from,
                    range_to=_to,
                    cont_flag=1,
                ),
            )
            if resp and resp.get("candles"):
                return resp["candles"]
            # Check for rate-limit in response body (Fyers returns 429 in json too)
            if resp and resp.get("code") == 429:
                raise Exception("API error (429): request limit reached")
            # empty/no candles — not a rate-limit, just no data
            return []
        except Exception as exc:
            exc_str = str(exc)
            is_rate_limit = (
                "429" in exc_str
                or "request limit" in exc_str.lower()
                or "too many" in exc_str.lower()
            )
            if is_rate_limit and attempt < len(_RETRY_DELAYS):
                logger.warning(
                    "hist_fetch_rate_limited",
                    symbol=symbol, year=year, attempt=attempt,
                    wait_next=_RETRY_DELAYS[attempt],
                )
                continue  # retry with back-off
            logger.warning("hist_fetch_failed", symbol=symbol, year=year, error=exc_str)
            return []
    return []


async def ingest_symbol(
    fyers: Any,
    ch: FnOClickHouseClient,
    symbol: str,
    start_year: int = _START_YEAR,
    force: bool = False,
    done_symbols: set[str] | None = None,
    failed_years_map: dict[str, set[int]] | None = None,
) -> dict[str, Any]:
    """Ingest daily OHLCV for one symbol, year by year.

    - If force=False and symbol is in done_symbols → skip entirely.
    - If symbol has previous failed years (failed_years_map) → only re-fetch
      those specific years instead of the full range. This prevents re-inserting
      candles for years that already succeeded, which was causing candle count
      to grow without instrument count increasing.
    Returns progress dict.
    """
    if not force and done_symbols and symbol in done_symbols:
        logger.debug("ingest_symbol_skip_done", symbol=symbol)
        return {"symbol": symbol, "status": "done", "bars": 0, "skipped": True}

    current_year = datetime.now(tz=IST).year

    # If we have a record of which years previously failed, only re-fetch those.
    # Otherwise fetch full range from start_year.
    if not force and failed_years_map and symbol in failed_years_map:
        years = sorted(failed_years_map[symbol])
        logger.info("ingest_symbol_resume_partial", symbol=symbol, retry_years=years)
    else:
        years = list(range(start_year, current_year + 1))

    all_candles: list[list] = []
    failed_years: list[int] = []
    for year in years:
        rows = await _fetch_year_chunk(fyers, symbol, year)
        if rows:
            all_candles.extend(rows)
        else:
            failed_years.append(year)
        # Rate sleep is already handled inside _fetch_year_chunk via _rate_limited_sleep()

    if not all_candles:
        return {"symbol": symbol, "status": "failed", "bars": 0, "failed_years": failed_years}

    # Deduplicate by timestamp
    seen: set[str] = set()
    deduped: list[list] = []
    for c in all_candles:
        key = str(c[0])
        if key not in seen:
            seen.add(key)
            deduped.append(c)
    deduped.sort(key=lambda c: c[0])

    # Write OHLCV to ClickHouse
    ohlcv_rows = [
        {
            "symbol":     symbol,
            "trade_date": _ts_to_date(c[0]),
            "open":       float(c[1]),
            "high":       float(c[2]),
            "low":        float(c[3]),
            "close":      float(c[4]),
            "volume":     int(c[5]),
        }
        for c in deduped
    ]
    await ch.upsert_ohlcv(ohlcv_rows)

    # Mark partial if some years failed — symbol needs a re-run later
    status = "partial" if failed_years else "done"
    if failed_years:
        logger.warning(
            "ingest_symbol_partial",
            symbol=symbol,
            bars=len(ohlcv_rows),
            failed_years=failed_years,
        )
    return {"symbol": symbol, "status": status, "bars": len(ohlcv_rows), "failed_years": failed_years}


def _ts_to_date(ts: int | float) -> str:
    """Convert Fyers epoch timestamp to YYYY-MM-DD string."""
    return datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")


# ─── Full universe ingestion ──────────────────────────────────────────────────

async def run_full_ingestion(
    fyers: Any,
    ch: FnOClickHouseClient,
    force: bool = False,
    progress_callback: Any = None,
) -> dict[str, Any]:
    """Ingest 10-year daily OHLCV for all 209 FnO symbols.

    Guarantees:
    - Only one ingestion can run at a time (singleton lock). If called while
      another run is active, returns immediately with {"already_running": True}.
    - Fully sequential symbol processing (_CONCURRENCY = 1) with a global
      rate limiter between every Fyers API call to prevent 429 storms.
    - Partial symbols (some years failed) are automatically retried up to
      _MAX_AUTO_RETRY_PASSES times, fetching ONLY the failed years each time.
      This fixes "candle count growing but instrument count frozen".
    - Progress is persisted per symbol after each ingest so the job is resumable.
    """
    lock = _get_ingest_lock()
    if lock.locked():
        logger.warning("ingest_already_running")
        return {"already_running": True}

    async with lock:
        return await _run_ingestion_under_lock(fyers, ch, force, progress_callback)


async def _run_ingestion_under_lock(
    fyers: Any,
    ch: FnOClickHouseClient,
    force: bool,
    progress_callback: Any,
) -> dict[str, Any]:
    """Inner ingestion logic — always called under the singleton lock."""
    symbols = list(EQUITY_FNO.keys())

    # Pre-load already-completed symbols and their failed years
    done_symbols: set[str] = set()
    failed_years_map: dict[str, set[int]] = {}  # symbol → set of failed years

    if not force:
        try:
            prog = await ch.get_ingest_progress()
            for r in prog:
                sym = r["symbol"]
                if r.get("status") == "done":
                    done_symbols.add(sym)
                elif r.get("status") in ("partial", "failed"):
                    # Parse failed_years from error_msg: "failed_years=2018,2019"
                    err = r.get("error_msg", "")
                    if "failed_years=" in err:
                        yrs_str = err.split("failed_years=")[-1].strip()
                        yrs = {int(y) for y in yrs_str.split(",") if y.strip().isdigit()}
                        if yrs:
                            failed_years_map[sym] = yrs
            skippable = len(done_symbols & set(symbols))
            logger.info(
                "ingest_resume",
                total=len(symbols),
                already_done=skippable,
                partial_to_retry=len(failed_years_map),
                to_fetch=len(symbols) - skippable,
            )
        except Exception as exc:
            logger.warning("ingest_progress_load_failed", error=str(exc))

    all_results: list[dict] = []
    total_done = 0

    # Seed live counter from already-done symbols so resume shows correct baseline
    _PIPELINE_LIVE["ingest_total"]   = len(symbols)
    _PIPELINE_LIVE["ingest_done"]    = len(done_symbols & set(symbols))
    _PIPELINE_LIVE["ingest_partial"] = len(failed_years_map)
    _PIPELINE_LIVE["ingest_failed"]  = 0
    _PIPELINE_LIVE["ingest_bars"]    = 0
    _PIPELINE_LIVE["ingest_current"] = ""

    async def _do_one(sym: str, fym: dict[str, set[int]] | None = None) -> dict:
        _PIPELINE_LIVE["ingest_current"] = sym
        result = await ingest_symbol(
            fyers, ch, sym,
            force=force,
            done_symbols=done_symbols,
            failed_years_map=fym,
        )
        if not result.get("skipped"):
            failed_yrs = result.get("failed_years", [])
            failed_yr_str = ",".join(str(y) for y in failed_yrs)
            try:
                await ch.upsert_progress([{
                    "symbol":        sym,
                    "status":        result["status"],
                    "bars_ingested": result.get("bars", 0),
                    "last_date":     date.today().isoformat(),
                    "error_msg":     f"failed_years={failed_yr_str}" if failed_yr_str else "",
                    "updated_at":    datetime.now(tz=IST).strftime("%Y-%m-%d %H:%M:%S"),
                }])
            except Exception as exc:
                logger.warning("ingest_progress_write_failed", symbol=sym, error=str(exc))
            if result["status"] == "done":
                done_symbols.add(sym)
                failed_years_map.pop(sym, None)
                _PIPELINE_LIVE["ingest_done"]    += 1
                _PIPELINE_LIVE["ingest_partial"] = max(0, _PIPELINE_LIVE["ingest_partial"] - 1)
            elif failed_yrs:
                failed_years_map[sym] = set(failed_yrs)
                _PIPELINE_LIVE["ingest_partial"] += 1
            else:
                _PIPELINE_LIVE["ingest_failed"] += 1
            _PIPELINE_LIVE["ingest_bars"] += result.get("bars", 0)
        return result

    # ── Main pass: process all symbols sequentially ───────────────────────
    for i, sym in enumerate(symbols):
        result = await _do_one(sym, failed_years_map if sym in failed_years_map else None)
        all_results.append(result)
        total_done += 1
        if progress_callback:
            progress_callback(total_done, len(symbols), sym)

    # ── Auto-retry passes: only fetch failed years for partial symbols ─────
    for retry_pass in range(1, _MAX_AUTO_RETRY_PASSES + 1):
        partial_syms = [s for s in symbols if s in failed_years_map]
        if not partial_syms:
            break
        logger.info(
            "ingest_auto_retry",
            retry_pass=retry_pass,
            symbols_to_retry=len(partial_syms),
        )
        # Extra cool-down between retry passes to let Fyers rate limit reset
        await asyncio.sleep(10.0 * retry_pass)

        for sym in partial_syms:
            result = await _do_one(sym, failed_years_map)
            # Update the original result entry
            for r in all_results:
                if r["symbol"] == sym:
                    r.update(result)
                    break
            else:
                all_results.append(result)
            total_done += 1
            if progress_callback:
                progress_callback(total_done, len(symbols) + len(partial_syms), sym)

    done_count    = sum(1 for r in all_results if r.get("status") == "done")
    partial_count = sum(1 for r in all_results if r.get("status") == "partial")
    failed_count  = sum(1 for r in all_results if r.get("status") == "failed")
    skipped_count = sum(1 for r in all_results if r.get("skipped"))
    total_bars    = sum(r.get("bars", 0) for r in all_results)

    # Mark ingestion complete in live counter
    _PIPELINE_LIVE["ingest_current"] = ""

    logger.info(
        "fno_hist_ingest_complete",
        done=done_count, partial=partial_count,
        failed=failed_count, skipped=skipped_count,
        total_bars=total_bars,
    )
    return {
        "symbols_done":    done_count,
        "symbols_partial": partial_count,
        "symbols_failed":  failed_count,
        "symbols_skipped": skipped_count,
        "total_bars":      total_bars,
    }


# ─── Unified pipeline: ingest → interleaved compute ──────────────────────────

async def run_pipeline(
    fyers: Any,
    ch: FnOClickHouseClient,
    force: bool = False,
) -> dict[str, Any]:
    """Single automated pipeline: ingest all symbols, compute features in batches.

    1. Ingests symbols sequentially (Fyers rate-limited).
    2. After every _COMPUTE_BATCH_SIZE symbols complete ingestion, kicks off a
       feature compute batch for those symbols while ingestion continues.
       Only one compute batch runs at a time (previous must finish first).
    3. After all ingestion + retries finish, runs a final catch-all compute pass
       for any remaining symbols.

    Progress is tracked in _PIPELINE_LIVE — the status endpoint reads this
    dict directly (no ClickHouse queries needed while running).
    """
    _reset_pipeline_live(total=len(EQUITY_FNO))

    logger.info("pipeline_start", total_symbols=len(EQUITY_FNO))

    # ── Phase 1: Ingestion (+ interleaved compute batches) ────────────────
    _PIPELINE_LIVE["phase"] = "ingest"
    ingest_result = await run_full_ingestion(fyers, ch, force=force)

    if ingest_result.get("already_running"):
        _PIPELINE_LIVE["phase"] = "error"
        return {"error": "Ingestion already running from a previous trigger."}

    # ── Phase 2: Full feature compute ─────────────────────────────────────
    # Reconnect ClickHouse client — pooled connections go stale during the
    # long ingestion phase (ClickHouse closes idle connections after ~10s).
    await ch.reconnect()

    _PIPELINE_LIVE["phase"] = "compute"
    logger.info("pipeline_compute_start")

    def _on_compute_progress(success: bool | None, *, total: int = 0) -> None:
        if total:
            _PIPELINE_LIVE["compute_total"] = total
        elif success is True:
            _PIPELINE_LIVE["compute_done"] += 1
        elif success is False:
            _PIPELINE_LIVE["compute_errors"] += 1

    compute_result = await run_feature_pipeline(
        ch, progress_cb=_on_compute_progress,
    )
    _PIPELINE_LIVE["compute_feat_rows"]  = compute_result.get("feature_rows", 0)
    _PIPELINE_LIVE["compute_label_rows"] = compute_result.get("outcome_rows", 0)

    _PIPELINE_LIVE["phase"] = "done"
    logger.info("pipeline_complete", ingest=ingest_result, compute=compute_result)

    return {
        "ingest":  ingest_result,
        "compute": compute_result,
    }


# ─── Feature computation ──────────────────────────────────────────────────────

def _rsi(closes: list[float], n: int = 14) -> float:
    if len(closes) < n + 1:
        return 50.0
    gains, losses = [], []
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        gains.append(max(d, 0.0))
        losses.append(max(-d, 0.0))
    ag = sum(gains[-n:]) / n
    al = sum(losses[-n:]) / n
    if al == 0:
        return 100.0
    return round(100 - 100 / (1 + ag / al), 2)


def _roc(closes: list[float], n: int) -> float:
    if len(closes) < n + 1:
        return 0.0
    base = closes[-(n + 1)]
    if base == 0:
        return 0.0
    return round((closes[-1] - base) / base * 100, 3)


def _hv(closes: list[float], n: int) -> float:
    """Annualised historical volatility from log-returns (%).

    Uses the standard close-to-close log-return estimator:
      HV = std(log(c[t]/c[t-1]), n) × sqrt(252) × 100
    """
    if len(closes) < n + 1:
        return 0.0
    log_rets = [
        math.log(closes[-n + k] / closes[-n + k - 1])
        for k in range(n)
        if closes[-n + k - 1] > 0 and closes[-n + k] > 0
    ]
    if len(log_rets) < 2:
        return 0.0
    mean = sum(log_rets) / len(log_rets)
    variance = sum((r - mean) ** 2 for r in log_rets) / (len(log_rets) - 1)
    return round(math.sqrt(variance * 252) * 100, 3)


def _vap_profile(candles: list[list], n_buckets: int = 100) -> tuple[float | None, float | None, float | None]:
    """Volume-at-Price profile from daily OHLCV candles.

    Distributes each bar's volume across `n_buckets` price levels spanning
    the window's high-low range using a bell-curve weighting
    (70% near close, 15% near high, 15% near low) — better than uniform for
    daily candles where intraday distribution is unknown.

    Returns: (POC, VAH, VAL) — Value Area = 70% of total volume.
    """
    if not candles:
        return None, None, None

    all_highs  = [float(c[2]) for c in candles]
    all_lows   = [float(c[3]) for c in candles]
    all_closes = [float(c[4]) for c in candles]
    all_vols   = [max(float(c[5]), 1) for c in candles]

    lo = min(all_lows)
    hi = max(all_highs)
    span = hi - lo
    if span <= 0:
        return all_closes[-1], all_closes[-1], all_closes[-1]

    bucket_size = span / n_buckets
    vol_at_price = [0.0] * n_buckets

    for h, l, c, v in zip(all_highs, all_lows, all_closes, all_vols):
        # Three price anchors with weights
        anchors = [(c, 0.70), (h, 0.15), (l, 0.15)]
        for price, weight in anchors:
            idx = min(int((price - lo) / bucket_size), n_buckets - 1)
            vol_at_price[idx] += v * weight

    # POC = bucket with max volume
    poc_idx = max(range(n_buckets), key=lambda i: vol_at_price[i])
    poc = lo + (poc_idx + 0.5) * bucket_size

    # Value Area = buckets covering 70% of total volume, expanded outward from POC
    total_vol = sum(vol_at_price)
    target_vol = total_vol * 0.70
    vah_idx = poc_idx
    val_idx = poc_idx
    covered_vol = vol_at_price[poc_idx]

    while covered_vol < target_vol:
        can_up   = vah_idx + 1 < n_buckets
        can_down = val_idx - 1 >= 0
        if not can_up and not can_down:
            break
        up_vol   = vol_at_price[vah_idx + 1] if can_up else 0
        down_vol = vol_at_price[val_idx - 1] if can_down else 0
        if up_vol == 0 and down_vol == 0:
            # No more volume to cover — remaining buckets are empty
            break
        if up_vol >= down_vol:
            vah_idx += 1
            covered_vol += up_vol
        else:
            val_idx -= 1
            covered_vol += down_vol

    vah = lo + (vah_idx + 1) * bucket_size
    val = lo + val_idx * bucket_size
    return round(poc, 2), round(vah, 2), round(val, 2)


def compute_features_for_symbol(
    symbol: str,
    candles: list[list],            # [[ts, o, h, l, c, v], ...] oldest first
    sector_regime_raw: float = 10,  # 0-20 from sector engine (simplified: use 10 neutral for historical)
    feature_start_ts: int = 0,      # skip candles before this epoch (0 = compute all)
) -> list[dict[str, Any]]:
    """Compute indicator features for every date in the candle series.

    Returns one dict per date (requires at least 60 bars for warm-up).
    Uses early candles as warm-up data for indicators but only emits
    feature rows for dates >= feature_start_ts.
    """
    inst = get_instrument(symbol)
    sector = inst.sector if inst else "Unknown"

    results: list[dict] = []
    n = len(candles)
    warmup = 60  # need enough bars for all indicators
    _MAX_WINDOW = 150

    # Pre-extract float arrays once to avoid per-iteration list comprehensions
    all_closes = [float(c[4]) for c in candles]
    all_vols   = [float(c[5]) for c in candles]

    for i in range(warmup, n):
        # Skip early candles — use them only as warm-up for indicator windows
        if feature_start_ts and candles[i][0] < feature_start_ts:
            continue

        close = all_closes[i]
        if close <= 0:
            continue

        # Sliding window indices
        ws = max(0, i + 1 - _MAX_WINDOW)
        window   = candles[ws: i + 1]
        w_closes = all_closes[ws: i + 1]
        w_vols   = all_vols[ws: i + 1]

        trade_date = _ts_to_date(candles[i][0])

        # ── momentum ─────────────────────────────────────────────────────
        rsi  = _rsi(w_closes[-30:])          # RSI only needs ~30 bars
        roc5 = _roc(w_closes, 5)
        roc20 = _roc(w_closes, 20)

        # ── trend ─────────────────────────────────────────────────────────
        adx  = _adx(window[-30:], 14)
        sma20 = _sma(w_closes[-25:], 20)
        ema50 = _ema(w_closes, 50)           # needs 150 bars for stability
        sma20_pct = round((close - sma20) / sma20 * 100, 3) if sma20 else 0.0
        ema50_pct = round((close - ema50) / ema50 * 100, 3) if ema50 else 0.0

        # ── volatility ────────────────────────────────────────────────────
        atr     = _atr(window[-20:], 14)
        atr_pct = round(atr / close * 100, 3) if close else 0.0

        bb_widths = _bollinger_width(w_closes[-30:], 20)
        bb_w  = round(bb_widths[-1], 3) if bb_widths else 0.0
        # BB position: (close - lower) / (upper - lower)
        sma20v = _sma(w_closes[-20:], 20) or close
        std20  = _std_list(w_closes[-20:])
        upper  = sma20v + 2 * std20
        lower  = sma20v - 2 * std20
        bb_pos = round((close - lower) / (upper - lower), 3) if (upper - lower) > 0 else 0.5

        # ── historical volatility (log-return estimator) ──────────────────
        hv5  = _hv(w_closes[-7:], 5)        # only need last n+1 closes
        hv20 = _hv(w_closes[-22:], 20)
        hv60 = _hv(w_closes, 60) if len(w_closes) >= 61 else hv20
        vol_regime = round(hv20 / hv60, 3) if hv60 > 0 else 1.0

        # ── liquidity ─────────────────────────────────────────────────────
        avg_vol20 = sum(w_vols[-21:-1]) / 20 if len(w_vols) >= 21 else (w_vols[-1] or 1)
        vol_ratio = round(w_vols[-1] / avg_vol20, 3) if avg_vol20 > 0 else 1.0

        # ── market profile (VAP with 100 price buckets) ───────────────────
        # Weekly: last 5 trading days (~1 week of candles)
        # Monthly: last 21 trading days (~1 month of candles)
        # Uses _vap_profile which distributes volume with close/high/low weighting
        # for a more accurate POC than the simple range approximation.
        poc_w, vah_w, val_w = _vap_profile(window[-5:])
        poc_m, vah_m, val_m = _vap_profile(window[-21:])

        def _pct(lvl: float | None) -> float:
            if lvl is None or close == 0:
                return 0.0
            return round((close - lvl) / close * 100, 3)

        weekly_poc_pct  = _pct(poc_w)
        monthly_poc_pct = _pct(poc_m)
        weekly_vah_pct  = _pct(vah_w)
        weekly_val_pct  = _pct(val_w)
        monthly_vah_pct = _pct(vah_m)
        monthly_val_pct = _pct(val_m)

        # ── simplified composite score (no sector context in historical) ──
        # Sector regime: use neutral (10/20 → 50%) since we don't recompute sector RRG historically
        sec_score     = (sector_regime_raw / 20.0) * 100

        # RS score: use RSI as proxy (no sector basket in historical calc)
        rs_score = min(100, max(0, (rsi - 30) / 40 * 100))  # 30-70 RSI → 0-100

        # Monthly profile score
        if vah_m and val_m and poc_m:
            rng = vah_m - val_m or 1.0
            if close >= vah_m:
                monthly_s = 90.0
            elif close >= poc_m:
                monthly_s = 60.0 + 30.0 * (close - poc_m) / (vah_m - poc_m + 0.001)
            elif close >= val_m:
                monthly_s = 30.0 + 30.0 * (close - val_m) / (poc_m - val_m + 0.001)
            else:
                monthly_s = max(0, 30.0 - 30.0 * (val_m - close) / (rng + 0.001))
        else:
            monthly_s = 50.0

        # Weekly profile score
        if vah_w and val_w and poc_w:
            if close >= vah_w:
                weekly_s = 90.0
            elif close >= poc_w:
                weekly_s = 60.0 + 30.0 * (close - poc_w) / (vah_w - poc_w + 0.001)
            elif close >= val_w:
                weekly_s = 30.0 + 30.0 * (close - val_w) / (poc_w - val_w + 0.001)
            else:
                weekly_s = max(0, 30.0 - 30.0 * (val_w - close) / ((vah_w - val_w) + 0.001))
        else:
            weekly_s = 50.0

        # Trend expansion score
        adx_s   = 100 if adx >= 30 else 75 if adx >= 25 else 50 if adx >= 20 else 25
        atr_10  = _atr(window[-15:], 5) if len(window) >= 15 else atr
        atr_p10 = _atr(window[-30:-15], 5) if len(window) >= 30 else atr_10
        exp_r   = (atr_10 / atr_p10) if atr_p10 > 0 else 1.0
        exp_s   = 100 if exp_r >= 1.5 else 75 if exp_r >= 1.2 else 50 if exp_r >= 1.0 else 25
        trend_s = adx_s * 0.5 + exp_s * 0.5

        # Volatility compression-release
        bw_series = _bollinger_width(w_closes[-25:], 20)
        if len(bw_series) >= 10:
            min_bw = min(bw_series[-10:])
            if min_bw > 0 and bw_series[-1] / min_bw >= 1.3:
                vcr_s = 90.0
            elif min_bw > 0 and bw_series[-1] / min_bw <= 0.7:
                vcr_s = 70.0
            else:
                vcr_s = 40.0
        else:
            vcr_s = 50.0

        # Liquidity
        liq_s = 100 if vol_ratio >= 2 else 80 if vol_ratio >= 1.5 else 60 if vol_ratio >= 1 else 30

        # Composite (base weights)
        composite = round(
            sec_score   * 0.20 +
            rs_score    * 0.15 +
            monthly_s   * 0.20 +
            weekly_s    * 0.15 +
            trend_s     * 0.15 +
            vcr_s       * 0.10 +
            liq_s       * 0.05,
            2,
        )
        # short_swing_30m lane weights
        ss_score = round(
            sec_score * 0.15 + rs_score * 0.15 + monthly_s * 0.10 +
            weekly_s  * 0.25 + trend_s  * 0.25 + vcr_s * 0.05 + liq_s * 0.05, 2
        )
        # swing_hourly lane weights
        sh_score = round(
            sec_score * 0.25 + rs_score * 0.15 + monthly_s * 0.25 +
            weekly_s  * 0.10 + trend_s  * 0.10 + vcr_s * 0.10 + liq_s * 0.05, 2
        )

        results.append({
            "symbol":            symbol,
            "trade_date":        trade_date,
            "sector":            sector,
            "close":             close,
            "atr_pct":           atr_pct,
            "rsi_14":            rsi,
            "roc_5":             roc5,
            "roc_20":            roc20,
            "adx_14":            round(adx, 2),
            "sma20_pct":         sma20_pct,
            "ema50_pct":         ema50_pct,
            "bb_width":          bb_w,
            "bb_position":       bb_pos,
            "vol_ratio":         vol_ratio,
            "hv_5":              hv5,
            "hv_20":             hv20,
            "hv_60":             hv60,
            "vol_regime":        vol_regime,
            "weekly_poc_pct":    weekly_poc_pct,
            "monthly_poc_pct":   monthly_poc_pct,
            "weekly_vah_pct":    weekly_vah_pct,
            "weekly_val_pct":    weekly_val_pct,
            "monthly_vah_pct":   monthly_vah_pct,
            "monthly_val_pct":   monthly_val_pct,
            "composite_score":   composite,
            "short_swing_score": ss_score,
            "swing_hourly_score": sh_score,
        })

    return results


# ─── Outcome labeling ─────────────────────────────────────────────────────────

def compute_outcome_labels(
    symbol: str,
    candles: list[list],   # [[ts, o, h, l, c, v], ...] oldest first
    features: list[dict] | None = None,  # pre-computed features for HV lookup
) -> list[dict[str, Any]]:
    """Compute forward returns, move buckets, and volatility-normalised sigma moves.

    move_sigma_5d  = ret_5d  / (hv_20 / sqrt(252) * sqrt(5))
    move_sigma_10d = ret_10d / (hv_20 / sqrt(252) * sqrt(10))

    A sigma value of 2 means the stock moved 2× its statistically expected 5d move.
    Low-vol stocks with high sigma moves are the most option-efficient candidates.
    """
    closes = [float(c[4]) for c in candles]
    highs  = [float(c[2]) for c in candles]
    lows   = [float(c[3]) for c in candles]
    n      = len(candles)

    # Build hv_20 lookup by trade_date from features if provided
    hv20_by_date: dict[str, float] = {}
    if features:
        for f in features:
            hv20_by_date[f["trade_date"]] = float(f.get("hv_20") or 0.0)

    results: list[dict] = []
    max_fwd = 15  # need 15 forward bars

    for i in range(n - max_fwd - 1):
        c0 = closes[i]
        if c0 <= 0:
            continue
        trade_date = _ts_to_date(candles[i][0])

        # Look up HV20 for sigma-normalisation; fall back to computing inline
        hv20 = hv20_by_date.get(trade_date)
        if not hv20:
            hv20 = _hv(closes[max(0, i - 19): i + 1], min(20, i + 1))

        def ret(j: int) -> float:
            return round((closes[i + j] - c0) / c0 * 100, 4) if len(closes) > i + j else 0.0

        def mfe(days: int) -> float:
            """Max high over next `days` bars as % of c0."""
            window_h = highs[i + 1: i + days + 1]
            if not window_h:
                return 0.0
            return round((max(window_h) - c0) / c0 * 100, 4)

        def mae(days: int) -> float:
            """Max low drop over next `days` bars as % of c0 (negative)."""
            window_l = lows[i + 1: i + days + 1]
            if not window_l:
                return 0.0
            return round((min(window_l) - c0) / c0 * 100, 4)

        def hit_bull(pct: float, days: int) -> int:
            """Did any close in next `days` bars reach +pct%?"""
            for j in range(1, days + 1):
                if i + j < n and closes[i + j] >= c0 * (1 + pct / 100):
                    return 1
            return 0

        def hit_bear(pct: float, days: int) -> int:
            for j in range(1, days + 1):
                if i + j < n and closes[i + j] <= c0 * (1 - pct / 100):
                    return 1
            return 0

        r5d  = ret(5)
        r10d = ret(10)

        # Volatility-normalised sigma move
        # expected_5d_sigma  = daily_vol × sqrt(5)  where daily_vol = hv20/sqrt(252)/100
        # move_sigma_5d = ret_5d% / (hv20 / sqrt(252) * sqrt(5) * 100)
        def _sigma(ret_pct: float, days: int) -> float:
            if not hv20 or hv20 <= 0:
                return 0.0
            expected_pct = (hv20 / math.sqrt(252)) * math.sqrt(days)
            return round(ret_pct / expected_pct, 3) if expected_pct > 0 else 0.0

        results.append({
            "symbol":          symbol,
            "trade_date":      trade_date,
            "ret_1d":          ret(1),
            "ret_3d":          ret(3),
            "ret_5d":          r5d,
            "ret_10d":         r10d,
            "ret_15d":         ret(15),
            "mfe_3d":          mfe(3),
            "mae_3d":          mae(3),
            "mfe_5d":          mfe(5),
            "mae_5d":          mae(5),
            "mfe_10d":         mfe(10),
            "mae_10d":         mae(10),
            "move_sigma_5d":   _sigma(r5d, 5),
            "move_sigma_10d":  _sigma(r10d, 10),
            "hit_3pct_bull":   hit_bull(3, 3),
            "hit_5pct_bull":   hit_bull(5, 5),
            "hit_10pct_bull":  hit_bull(10, 10),
            "hit_20pct_bull":  hit_bull(20, 15),
            "hit_3pct_bear":   hit_bear(3, 3),
            "hit_5pct_bear":   hit_bear(5, 5),
            "hit_10pct_bear":  hit_bear(10, 10),
            "hit_20pct_bear":  hit_bear(20, 15),
        })

    return results


# ─── Full feature + label pipeline ──────────────────────────────────────────

_FEATURE_CONCURRENCY = 4  # parallel ClickHouse reads + CPU compute workers


async def run_feature_pipeline(
    ch: FnOClickHouseClient,
    symbols: list[str] | None = None,
    from_date: str = "2015-01-01",
    to_date:   str | None = None,
    batch_size: int = 500,
    progress_cb: Any | None = None,
) -> dict[str, Any]:
    """Read OHLCV from ClickHouse, compute features + labels, write back.

    Runs _FEATURE_CONCURRENCY symbols in parallel — safe because this is
    pure ClickHouse I/O + CPU math, no Fyers API calls. Can run concurrently
    with ingestion for symbols that already have data.

    Only processes symbols that have ≥70 bars in fno_daily_ohlcv.
    Automatically detects which symbols have data even if ingestion is
    still in progress for the remaining symbols.

    Args:
        ch: ClickHouse client (already started).
        symbols: Subset of symbols (None = all symbols with data).
        from_date: Start of feature window.
        to_date: End date (defaults to today).
        batch_size: Number of feature rows per ClickHouse insert.
    """
    if to_date is None:
        to_date = date.today().isoformat()

    # If no explicit symbol list, auto-detect all symbols that have ≥70 bars
    # so we compute features for already-ingested symbols immediately without
    # waiting for the full 209-symbol ingestion to complete.
    if symbols is None:
        counts = await ch.count_ohlcv()
        target_symbols = [s for s, n in counts.items() if n >= 70]
        logger.info(
            "feature_pipeline_auto_detect",
            symbols_with_data=len(counts),
            symbols_with_enough_bars=len(target_symbols),
        )
    else:
        target_symbols = symbols

    feat_total = 0
    label_total = 0
    processed = 0
    skipped = 0
    sem = asyncio.Semaphore(_FEATURE_CONCURRENCY)

    # Expose total to caller so progress_cb can show X/total
    if progress_cb is not None:
        try:
            progress_cb(None, total=len(target_symbols))  # signal total
        except TypeError:
            pass  # callback doesn't accept total kwarg

    async def _process_one(sym: str) -> tuple[int, int]:
        """Fetch OHLCV, compute features + labels, write to ClickHouse."""
        async with sem:
            rows = await ch.get_ohlcv(sym, from_date, to_date)
            if len(rows) < 70:
                logger.debug("feature_pipeline_skip", symbol=sym, bars=len(rows))
                if progress_cb is not None:
                    try:
                        progress_cb(False)
                    except Exception:
                        pass
                return 0, 0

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

            # CPU-bound computation — run in thread pool to avoid blocking event loop
            # Only emit feature rows from last 5 years — earlier candles are warm-up.
            # This cuts compute time from ~7min/symbol to ~2.5min/symbol.
            _feat_start = int(datetime(datetime.now().year - 5, 1, 1).timestamp())
            loop = asyncio.get_running_loop()
            feats = await loop.run_in_executor(
                None, compute_features_for_symbol, sym, candles, 10, _feat_start
            )
            labels = await loop.run_in_executor(
                None, compute_outcome_labels, sym, candles, feats
            )

            # Write features in batches
            for i in range(0, len(feats), batch_size):
                await ch.upsert_features(feats[i: i + batch_size])

            # Write labels in batches
            for i in range(0, len(labels), batch_size):
                await ch.upsert_outcomes(labels[i: i + batch_size])

            logger.debug(
                "feature_pipeline_done",
                symbol=sym, feats=len(feats), labels=len(labels),
            )
            if progress_cb is not None:
                try:
                    progress_cb(True)
                except Exception:
                    pass
            return len(feats), len(labels)

    # Run all symbols concurrently, capped at _FEATURE_CONCURRENCY
    tasks = [_process_one(s) for s in target_symbols]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    failed_syms: list[str] = []
    for sym, r in zip(target_symbols, results):
        if isinstance(r, Exception):
            logger.warning("feature_pipeline_error", symbol=sym, error=str(r))
            failed_syms.append(sym)
            skipped += 1
        else:
            f, lb = r
            if f == 0:
                skipped += 1
            else:
                feat_total  += f
                label_total += lb
                processed   += 1

    # Retry symbols that raised exceptions (once, with a short pause)
    if failed_syms:
        logger.info("feature_pipeline_retry", symbols=len(failed_syms))
        await asyncio.sleep(5.0)
        retry_tasks = [_process_one(s) for s in failed_syms]
        retry_results = await asyncio.gather(*retry_tasks, return_exceptions=True)
        for sym, r in zip(failed_syms, retry_results):
            if isinstance(r, Exception):
                logger.error("feature_pipeline_retry_failed", symbol=sym, error=str(r))
            else:
                f, lb = r
                if f > 0:
                    feat_total  += f
                    label_total += lb
                    processed   += 1
                    skipped     -= 1  # no longer skipped

    logger.info(
        "feature_pipeline_complete",
        symbols_processed=processed,
        symbols_skipped=skipped,
        feat_rows=feat_total,
        label_rows=label_total,
    )
    return {
        "symbols_processed": processed,
        "symbols_skipped":   skipped,
        "feature_rows":      feat_total,
        "outcome_rows":      label_total,
    }
