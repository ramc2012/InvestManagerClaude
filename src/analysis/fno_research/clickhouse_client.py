"""ClickHouse client for FnO Research historical analytics.

All writes use ClickHouse HTTP interface (JSONEachRow format).
All reads return plain Python dicts — no ORM, pure columnar SQL.

Tables managed here:
  fno_daily_ohlcv          — 10-year daily OHLCV for 209 symbols + sector indices
  fno_historical_features  — pre-computed factor indicators per symbol-date
  fno_outcome_labels       — forward-return and move-bucket labels per symbol-date
  fno_ingest_progress      — ingestion job tracking per symbol
"""

from __future__ import annotations

import asyncio
import json
from typing import Any, Sequence

import httpx

from src.config.settings import get_settings
from src.utils.logger import get_logger

_CH_RETRY_DELAYS = [2.0, 5.0, 15.0]  # back-off for transient ClickHouse errors

logger = get_logger(__name__)

# ── DDL ──────────────────────────────────────────────────────────────────────

_DDL: list[str] = [
    # Raw daily OHLCV — canonical price store for analytics (NSE + US)
    """
    CREATE TABLE IF NOT EXISTS fno_daily_ohlcv (
        market      LowCardinality(String) DEFAULT 'NSE',
        symbol      LowCardinality(String),
        trade_date  Date,
        open        Float64,
        high        Float64,
        low         Float64,
        close       Float64,
        volume      Int64
    ) ENGINE = ReplacingMergeTree()
    ORDER BY (market, symbol, trade_date)
    SETTINGS index_granularity = 8192
    """,

    # Pre-computed technical indicators per symbol × date
    # These feed directly into the 7-factor scoring model.
    """
    CREATE TABLE IF NOT EXISTS fno_historical_features (
        market              LowCardinality(String) DEFAULT 'NSE',
        symbol              LowCardinality(String),
        trade_date          Date,
        sector              LowCardinality(String),
        -- price context
        close               Float64,
        atr_pct             Float64,   -- ATR(14) / close * 100
        -- momentum
        rsi_14              Float64,   -- 0-100
        roc_5               Float64,   -- % rate-of-change 5d
        roc_20              Float64,   -- % rate-of-change 20d
        -- trend
        adx_14              Float64,   -- 0-100
        sma20_pct           Float64,   -- (close - SMA20) / SMA20 * 100
        ema50_pct           Float64,   -- (close - EMA50) / EMA50 * 100
        -- volatility
        bb_width            Float64,   -- (upper-lower)/mid * 100
        bb_position         Float64,   -- (close-lower)/(upper-lower), 0-1
        vol_ratio           Float64,   -- volume / avg_volume_20
        -- historical volatility (log-returns std, annualised %)
        hv_5                Float64,   -- 5-day realised vol, annualised %
        hv_20               Float64,   -- 20-day realised vol, annualised %
        hv_60               Float64,   -- 60-day realised vol, annualised %
        vol_regime          Float64,   -- hv_20/hv_60  (<1=contracting, >1=expanding)
        -- profile levels (30m-candle VAP when available, else daily approx)
        weekly_poc_pct      Float64,   -- (close - weekly_poc) / close * 100
        monthly_poc_pct     Float64,   -- (close - monthly_poc) / close * 100
        weekly_vah_pct      Float64,
        weekly_val_pct      Float64,
        monthly_vah_pct     Float64,
        monthly_val_pct     Float64,
        -- composite scores (same algorithm as live ranking)
        composite_score     Float64,   -- 0-100
        short_swing_score   Float64,   -- 0-100
        swing_hourly_score  Float64    -- 0-100
    ) ENGINE = ReplacingMergeTree()
    ORDER BY (market, symbol, trade_date)
    SETTINGS index_granularity = 8192
    """,

    # Forward return labels — written after OHLCV is fully ingested
    """
    CREATE TABLE IF NOT EXISTS fno_outcome_labels (
        market              LowCardinality(String) DEFAULT 'NSE',
        symbol              LowCardinality(String),
        trade_date          Date,
        -- raw forward returns (close-to-close)
        ret_1d              Float64,
        ret_3d              Float64,
        ret_5d              Float64,
        ret_10d             Float64,
        ret_15d             Float64,
        -- max favorable / adverse excursion (high/low based)
        mfe_3d              Float64,  -- max high over next 3 days vs entry close
        mae_3d              Float64,  -- max low drop over next 3 days
        mfe_5d              Float64,
        mae_5d              Float64,
        mfe_10d             Float64,
        mae_10d             Float64,
        -- volatility-normalised move (Sharpe-like: ret_5d / expected_5d_sigma)
        -- expected_5d_sigma = hv_20 / sqrt(252) * sqrt(5)
        move_sigma_5d       Float64,  -- signed σ-units; >2 = 2-sigma bull event
        move_sigma_10d      Float64,  -- signed σ-units over 10-day window
        -- bullish move buckets (did close reach +N% within the window?)
        hit_3pct_bull       UInt8,   -- 1 if any of next 3d close >= +3%
        hit_5pct_bull       UInt8,   -- 1 if any of next 5d close >= +5%
        hit_10pct_bull      UInt8,   -- 1 if any of next 10d close >= +10%
        hit_20pct_bull      UInt8,   -- 1 if any of next 15d close >= +20%
        -- bearish move buckets
        hit_3pct_bear       UInt8,
        hit_5pct_bear       UInt8,
        hit_10pct_bear      UInt8,
        hit_20pct_bear      UInt8
    ) ENGINE = ReplacingMergeTree()
    ORDER BY (market, symbol, trade_date)
    SETTINGS index_granularity = 8192
    """,

    # Per-symbol ingestion progress tracking
    """
    CREATE TABLE IF NOT EXISTS fno_ingest_progress (
        market          LowCardinality(String) DEFAULT 'NSE',
        symbol          LowCardinality(String),
        status          LowCardinality(String),  -- pending/running/done/failed
        bars_ingested   Int64,
        last_date       Date,
        error_msg       String,
        updated_at      DateTime
    ) ENGINE = ReplacingMergeTree(updated_at)
    ORDER BY (market, symbol)
    """,
]

# Migration DDL — add market column to existing tables (safe to run repeatedly)
_MIGRATION_DDL: list[str] = [
    "ALTER TABLE fno_daily_ohlcv ADD COLUMN IF NOT EXISTS market LowCardinality(String) DEFAULT 'NSE'",
    "ALTER TABLE fno_historical_features ADD COLUMN IF NOT EXISTS market LowCardinality(String) DEFAULT 'NSE'",
    "ALTER TABLE fno_outcome_labels ADD COLUMN IF NOT EXISTS market LowCardinality(String) DEFAULT 'NSE'",
    "ALTER TABLE fno_ingest_progress ADD COLUMN IF NOT EXISTS market LowCardinality(String) DEFAULT 'NSE'",
]


class FnOClickHouseClient:
    """Thin async wrapper around ClickHouse HTTP for FnO analytics."""

    def __init__(self) -> None:
        self._s = get_settings()
        self._base = self._s.clickhouse_http_url
        self._db   = self._s.clickhouse_database
        self._user = self._s.clickhouse_user
        self._pw   = self._s.clickhouse_password
        self._client: httpx.AsyncClient | None = None

    # ── lifecycle ────────────────────────────────────────────────────────

    def _make_client(self) -> httpx.AsyncClient:
        """Create an httpx client with connection-per-request (no keepalive).

        ClickHouse closes idle HTTP connections after ~10s.  If the client
        holds pooled keep-alive sockets that the server already closed, the
        next request hangs in CLOSE_WAIT indefinitely.  Setting
        max_keepalive_connections=0 forces a fresh TCP connection for every
        request — slightly more overhead but 100% reliable.
        """
        return httpx.AsyncClient(
            timeout=httpx.Timeout(120.0, connect=10.0),
            limits=httpx.Limits(
                max_connections=20,
                max_keepalive_connections=0,  # no keepalive — avoids stale CLOSE_WAIT
            ),
            auth=(self._user, self._pw) if self._pw else None,
        )

    async def start(self) -> None:
        self._client = self._make_client()
        await self._ensure_db()
        await self._run_ddl()
        logger.info("fno_clickhouse_ready", db=self._db, url=self._base)

    async def reconnect(self) -> None:
        """Close and recreate the httpx client (clears stale pooled connections)."""
        if self._client:
            await self._client.aclose()
        self._client = self._make_client()
        logger.info("fno_clickhouse_reconnected")

    async def stop(self) -> None:
        if self._client:
            await self._client.aclose()

    # ── internal ─────────────────────────────────────────────────────────

    async def _ensure_db(self) -> None:
        await self._exec(f"CREATE DATABASE IF NOT EXISTS {self._db}")

    async def _run_ddl(self) -> None:
        for stmt in _DDL:
            try:
                await self._exec(stmt)
            except Exception as exc:
                logger.warning("fno_ch_ddl_warning", error=str(exc))
        # Run migrations to add market column to existing tables
        for stmt in _MIGRATION_DDL:
            try:
                await self._exec(stmt)
            except Exception as exc:
                logger.debug("fno_ch_migration_skip", error=str(exc))

    async def _exec(self, sql: str, params: dict | None = None) -> None:
        assert self._client
        url = f"{self._base}/?database={self._db}"
        r = await self._client.post(url, content=sql.encode())
        if r.status_code >= 400:
            raise RuntimeError(f"ClickHouse error {r.status_code}: {r.text[:300]}")

    async def _query(self, sql: str) -> list[dict[str, Any]]:
        assert self._client
        url = f"{self._base}/?database={self._db}&default_format=JSONEachRow"
        last_exc: Exception | None = None
        for attempt, delay in enumerate([0.0] + _CH_RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            try:
                r = await self._client.post(url, content=sql.encode())
                if r.status_code >= 400:
                    raise RuntimeError(f"ClickHouse query error {r.status_code}: {r.text[:300]}")
                lines = [ln for ln in r.text.strip().splitlines() if ln.strip()]
                return [json.loads(ln) for ln in lines]
            except (httpx.TimeoutException, httpx.NetworkError, RuntimeError) as exc:
                last_exc = exc
                logger.warning(
                    "ch_query_retry", attempt=attempt,
                    error=str(exc)[:120], wait_next=_CH_RETRY_DELAYS[attempt] if attempt < len(_CH_RETRY_DELAYS) else 0,
                )
        raise RuntimeError(f"ClickHouse query failed after retries: {last_exc}")

    async def _insert(self, table: str, rows: list[dict[str, Any]]) -> None:
        """Bulk insert rows as JSONEachRow with retry."""
        if not rows:
            return
        assert self._client
        body = "\n".join(json.dumps(r) for r in rows)
        url = (
            f"{self._base}/?database={self._db}"
            f"&query=INSERT+INTO+{table}+FORMAT+JSONEachRow"
        )
        last_exc: Exception | None = None
        for attempt, delay in enumerate([0.0] + _CH_RETRY_DELAYS):
            if delay:
                await asyncio.sleep(delay)
            try:
                r = await self._client.post(url, content=body.encode())
                if r.status_code >= 400:
                    raise RuntimeError(f"ClickHouse insert error {r.status_code}: {r.text[:300]}")
                return
            except (httpx.TimeoutException, httpx.NetworkError, RuntimeError) as exc:
                last_exc = exc
                logger.warning(
                    "ch_insert_retry", table=table, rows=len(rows), attempt=attempt,
                    error=str(exc)[:120],
                )
        raise RuntimeError(f"ClickHouse insert into {table} failed after retries: {last_exc}")

    # ── public write APIs ─────────────────────────────────────────────────

    async def upsert_ohlcv(self, rows: list[dict[str, Any]], market: str = "NSE") -> None:
        """Insert daily OHLCV rows. ReplacingMergeTree handles dedup."""
        for r in rows:
            r.setdefault("market", market)
        await self._insert("fno_daily_ohlcv", rows)

    async def upsert_features(self, rows: list[dict[str, Any]], market: str = "NSE") -> None:
        for r in rows:
            r.setdefault("market", market)
        await self._insert("fno_historical_features", rows)

    async def upsert_outcomes(self, rows: list[dict[str, Any]], market: str = "NSE") -> None:
        for r in rows:
            r.setdefault("market", market)
        await self._insert("fno_outcome_labels", rows)

    async def upsert_progress(self, rows: list[dict[str, Any]], market: str = "NSE") -> None:
        for r in rows:
            r.setdefault("market", market)
        await self._insert("fno_ingest_progress", rows)

    # ── public read APIs ──────────────────────────────────────────────────

    async def get_ohlcv(self, symbol: str, from_date: str, to_date: str, market: str = "NSE") -> list[dict]:
        sql = f"""
        SELECT symbol, trade_date, open, high, low, close, volume
        FROM fno_daily_ohlcv FINAL
        WHERE market = '{market}'
          AND symbol = '{symbol}'
          AND trade_date BETWEEN '{from_date}' AND '{to_date}'
        ORDER BY trade_date
        """
        return await self._query(sql)

    async def get_all_symbols_ohlcv(self, from_date: str, to_date: str, market: str = "NSE") -> list[dict]:
        sql = f"""
        SELECT symbol, trade_date, open, high, low, close, volume
        FROM fno_daily_ohlcv
        WHERE market = '{market}'
          AND trade_date BETWEEN '{from_date}' AND '{to_date}'
        ORDER BY symbol, trade_date
        """
        return await self._query(sql)

    async def get_ingest_progress(self, market: str = "NSE") -> list[dict]:
        sql = f"SELECT * FROM fno_ingest_progress WHERE market = '{market}' ORDER BY symbol"
        return await self._query(sql)

    async def count_ohlcv(self, market: str = "NSE") -> dict[str, int]:
        """Return deduplicated bar count per symbol for given market.

        Uses FINAL so ReplacingMergeTree deduplication is applied before
        counting, avoiding inflated numbers from pre-compaction parts.
        NOTE: Expensive during active writes — use count_ohlcv_approx() for
        status/progress displays.
        """
        sql = f"""
        SELECT symbol, count() AS bars
        FROM fno_daily_ohlcv FINAL
        WHERE market = '{market}'
        GROUP BY symbol
        ORDER BY symbol
        """
        rows = await self._query(sql)
        return {r["symbol"]: int(r["bars"]) for r in rows}

    async def count_ohlcv_approx(self, market: str = "NSE") -> dict[str, int]:
        """Approximate bar count per symbol without FINAL deduplication.

        Fast even during active writes — suitable for progress/status displays.
        May slightly over-count on recently written symbols until ClickHouse
        merges parts, but is safe and sub-second.
        """
        sql = f"""
        SELECT symbol, count() AS bars
        FROM fno_daily_ohlcv
        WHERE market = '{market}'
        GROUP BY symbol
        ORDER BY symbol
        """
        rows = await self._query(sql)
        return {r["symbol"]: int(r["bars"]) for r in rows}

    # ── Analytics queries ──────────────────────────────────────────────────

    async def probability_table(
        self,
        score_field: str = "composite_score",
        direction: str = "bull",
        market: str = "NSE",
    ) -> list[dict]:
        """Bucket score into deciles, compute hit-rate for each move target.

        Returns rows like:
          { score_bucket, n, pct_3, pct_5, pct_10, pct_20,
            avg_ret_3d, avg_ret_5d, avg_mfe_5d }
        """
        bucket_expr = f"floor({score_field} / 10) * 10"
        if direction == "bull":
            cols = "hit_3pct_bull, hit_5pct_bull, hit_10pct_bull, hit_20pct_bull"
            ret_col = "ret_5d"
        else:
            cols = "hit_3pct_bear, hit_5pct_bear, hit_10pct_bear, hit_20pct_bear"
            ret_col = "ret_5d"

        hit_prefix = direction
        sql = f"""
        SELECT
            {bucket_expr}                                    AS score_bucket,
            count()                                          AS n,
            round(avg(o.hit_3pct_{hit_prefix})  * 100, 1)  AS pct_3,
            round(avg(o.hit_5pct_{hit_prefix})  * 100, 1)  AS pct_5,
            round(avg(o.hit_10pct_{hit_prefix}) * 100, 1)  AS pct_10,
            round(avg(o.hit_20pct_{hit_prefix}) * 100, 1)  AS pct_20,
            round(avg(o.ret_3d),  2)                        AS avg_ret_3d,
            round(avg(o.ret_5d),  2)                        AS avg_ret_5d,
            round(avg(o.mfe_5d),  2)                        AS avg_mfe_5d,
            round(avg(o.mae_5d),  2)                        AS avg_mae_5d
        FROM fno_historical_features f
        JOIN fno_outcome_labels o
          ON f.symbol = o.symbol AND f.trade_date = o.trade_date
        GROUP BY score_bucket
        ORDER BY score_bucket
        """
        return await self._query(sql)

    async def factor_analysis(
        self,
        factor: str,
        direction: str = "bull",
        symbol: str | None = None,
    ) -> list[dict]:
        """Distribution of outcomes per quintile of one factor.

        Returns rows: { quintile_label, n, pct_5, avg_ret_5d, avg_mfe_5d }
        """
        where = f"AND f.symbol = '{symbol}'" if symbol else ""
        ntile_expr = f"ntile(5) OVER (ORDER BY f.{factor})"
        hit_col = f"hit_5pct_{direction}"
        sql = f"""
        WITH base AS (
            SELECT
                {ntile_expr} AS q,
                f.{factor}   AS fval,
                o.{hit_col}  AS hit,
                o.ret_5d     AS ret,
                o.mfe_5d     AS mfe
            FROM fno_historical_features f
            JOIN fno_outcome_labels o
              ON f.symbol = o.symbol AND f.trade_date = o.trade_date
            WHERE 1=1 {where}
        )
        SELECT
            q                        AS quintile,
            count()                  AS n,
            round(min(fval),  1)     AS val_min,
            round(max(fval),  1)     AS val_max,
            round(avg(fval),  1)     AS val_avg,
            round(avg(hit)*100, 1)   AS pct_hit,
            round(avg(ret),  2)      AS avg_ret_5d,
            round(avg(mfe),  2)      AS avg_mfe_5d
        FROM base
        GROUP BY q
        ORDER BY q
        """
        return await self._query(sql)

    async def historical_moves(
        self,
        symbol: str | None = None,
        min_ret: float = 3.0,
        direction: str = "bull",
        limit: int = 200,
    ) -> list[dict]:
        """List historical big-move events with context features."""
        ret_filter = f"o.ret_5d >= {min_ret}" if direction == "bull" else f"o.ret_5d <= -{min_ret}"
        sym_filter = f"AND f.symbol = '{symbol}'" if symbol else ""
        sql = f"""
        SELECT
            f.symbol,
            f.trade_date,
            f.sector,
            f.close,
            f.composite_score,
            f.short_swing_score,
            f.swing_hourly_score,
            f.rsi_14,
            f.adx_14,
            f.atr_pct,
            f.roc_5,
            f.roc_20,
            f.bb_width,
            f.bb_position,
            f.vol_ratio,
            f.weekly_poc_pct,
            f.monthly_poc_pct,
            o.ret_1d,
            o.ret_3d,
            o.ret_5d,
            o.ret_10d,
            o.ret_15d,
            o.mfe_5d,
            o.mae_5d
        FROM fno_historical_features f
        JOIN fno_outcome_labels o
          ON f.symbol = o.symbol AND f.trade_date = o.trade_date
        WHERE {ret_filter} {sym_filter}
        ORDER BY o.ret_5d {'DESC' if direction == 'bull' else 'ASC'}
        LIMIT {limit}
        """
        return await self._query(sql)

    async def symbol_history(
        self,
        symbol: str,
        from_date: str = "2015-01-01",
    ) -> list[dict]:
        """Full feature + outcome history for one symbol (for chart rendering)."""
        sql = f"""
        SELECT
            f.trade_date,
            f.close,
            f.composite_score,
            f.short_swing_score,
            f.swing_hourly_score,
            f.rsi_14,
            f.adx_14,
            f.atr_pct,
            f.vol_ratio,
            f.bb_width,
            f.bb_position,
            o.ret_5d,
            o.mfe_5d,
            o.mae_5d,
            o.hit_5pct_bull,
            o.hit_5pct_bear
        FROM fno_historical_features f
        LEFT JOIN fno_outcome_labels o
          ON f.symbol = o.symbol AND f.trade_date = o.trade_date
        WHERE f.symbol = '{symbol}' AND f.trade_date >= '{from_date}'
        ORDER BY f.trade_date
        """
        return await self._query(sql)

    async def score_calibration(self) -> list[dict]:
        """Weight calibration helper.

        Returns Pearson-like correlation of each factor with 5d forward return,
        plus mean factor value on days that led to 5%+ moves.
        Useful for re-weighting the ranking model.
        """
        # Build one row per factor. ClickHouse doesn't allow ORDER BY on a
        # UNION ALL column alias at the same query level, so we wrap in a
        # subquery and sort in the outer SELECT.
        factors = [
            'rsi_14', 'adx_14', 'roc_5', 'roc_20',
            'bb_width', 'vol_ratio', 'weekly_poc_pct', 'monthly_poc_pct',
        ]
        branches = []
        for col in factors:
            branches.append(
                f"SELECT '{col}' AS factor,"
                f" round(corr(f.{col}, o.ret_5d), 4) AS corr_ret5d,"
                f" round(avg(f.{col}), 2) AS global_mean,"
                f" round(avgIf(f.{col}, o.hit_5pct_bull = 1), 2) AS mean_on_5pct_bull,"
                f" round(avgIf(f.{col}, o.hit_5pct_bear = 1), 2) AS mean_on_5pct_bear"
                f" FROM fno_historical_features AS f"
                f" INNER JOIN fno_outcome_labels AS o"
                f" ON f.symbol = o.symbol AND f.trade_date = o.trade_date"
            )
        inner = "\nUNION ALL\n".join(branches)
        sql = f"SELECT * FROM (\n{inner}\n) ORDER BY abs(corr_ret5d) DESC"
        return await self._query(sql)

    async def vol_adjusted_movers(
        self,
        min_sigma: float = 1.5,
        direction: str = 'bull',
        limit: int = 200,
        from_date: str = '2018-01-01',
    ) -> list[dict]:
        """Return historical events where the 5d move exceeded min_sigma standard deviations.

        move_sigma_5d = ret_5d / (hv_20/sqrt(252)*sqrt(5))
        A value of 2 means the stock moved 2× its expected 5-day sigma — a genuinely
        large move relative to its own volatility. These are the high-efficiency trades.

        Low-vol stocks with big sigma moves are the sweet spot for options buyers.
        """
        sign = '>= ' if direction == 'bull' else '<= -'
        sigma_filter = f"o.move_sigma_5d {sign}{min_sigma}"
        sql = f"""
        SELECT
            f.symbol,
            f.trade_date,
            f.sector,
            f.close,
            f.composite_score,
            f.short_swing_score,
            f.swing_hourly_score,
            f.hv_5,
            f.hv_20,
            f.hv_60,
            f.vol_regime,
            f.rsi_14,
            f.adx_14,
            f.bb_width,
            f.atr_pct,
            o.ret_5d,
            o.ret_10d,
            o.mfe_5d,
            o.mae_5d,
            o.move_sigma_5d
        FROM fno_historical_features AS f
        INNER JOIN fno_outcome_labels AS o
            ON f.symbol = o.symbol AND f.trade_date = o.trade_date
        WHERE {sigma_filter}
          AND o.ret_5d IS NOT NULL
          AND f.hv_20 > 0
          AND f.trade_date >= '{from_date}'
        ORDER BY abs(o.move_sigma_5d) DESC
        LIMIT {limit}
        """
        return await self._query(sql)

    async def vol_scatter(
        self,
        from_date: str = '2018-01-01',
        limit: int = 5000,
    ) -> list[dict]:
        """Scatter-plot data: HV20 (x) vs 5d return (y), coloured by sigma move.

        Each point represents one historical trading signal (both bull and bear).
        Low HV + high return = the options-efficient 'sweet spot' quadrant.
        Displayed as an SVG scatter chart in the UI.
        """
        sql = f"""
        SELECT
            f.symbol,
            f.trade_date,
            f.sector,
            round(f.hv_20, 2)           AS hv_20,
            round(o.ret_5d, 2)          AS ret_5d,
            round(o.move_sigma_5d, 2)   AS move_sigma_5d
        FROM fno_historical_features AS f
        INNER JOIN fno_outcome_labels AS o
            ON f.symbol = o.symbol AND f.trade_date = o.trade_date
        WHERE f.hv_20 > 0
          AND f.hv_20 < 120
          AND o.ret_5d IS NOT NULL
          AND abs(o.ret_5d) < 40
          AND f.trade_date >= '{from_date}'
        ORDER BY rand()
        LIMIT {limit}
        """
        return await self._query(sql)

    async def vol_regime_distribution(self) -> list[dict]:
        """Distribution of vol_regime buckets across the universe with forward-return stats.

        vol_regime = hv_20 / hv_60.  Buckets:
          <0.7  = deep contraction  (cheap options, best breakout window)
          0.7-0.9 = mild contraction (prime swing setup zone)
          0.9-1.1 = neutral
          1.1-1.3 = mild expansion (momentum phase)
          >1.3  = high expansion (options expensive, risk of mean-reversion)

        Returns fields matching the VolRegimeBucket TypeScript type:
          bucket, count, pct_of_universe, avg_ret_5d, hit_rate_5pct
        """
        sql = """
        SELECT
            multiIf(
                f.vol_regime < 0.7,  '<0.7',
                f.vol_regime < 0.9,  '0.7-0.9',
                f.vol_regime < 1.1,  '0.9-1.1',
                f.vol_regime < 1.3,  '1.1-1.3',
                '>1.3'
            )                                                         AS bucket,
            count()                                                   AS count,
            round(count() * 100.0 / sum(count()) OVER (), 1)          AS pct_of_universe,
            round(avg(o.ret_5d), 2)                                   AS avg_ret_5d,
            round(countIf(o.hit_5pct_bull = 1) * 100.0 / count(), 1) AS hit_rate_5pct
        FROM fno_historical_features AS f
        INNER JOIN fno_outcome_labels AS o
            ON f.symbol = o.symbol AND f.trade_date = o.trade_date
        WHERE o.ret_5d IS NOT NULL AND f.hv_20 > 0 AND f.vol_regime > 0
        GROUP BY bucket
        ORDER BY bucket
        """
        return await self._query(sql)

    async def score_calibration(self) -> list[dict]:
        """Weight calibration helper — now includes HV factors.

        Returns Pearson correlation of each factor with 5d forward return,
        plus mean factor value on days that led to 5%+ moves.
        Useful for re-weighting the ranking model.
        """
        # Build one row per factor. ClickHouse doesn't allow ORDER BY on a
        # UNION ALL column alias at the same query level, so we wrap in a
        # subquery and sort in the outer SELECT.
        factors = [
            'rsi_14', 'adx_14', 'roc_5', 'roc_20',
            'bb_width', 'vol_ratio', 'hv_20', 'vol_regime',
            'weekly_poc_pct', 'monthly_poc_pct',
        ]
        branches = []
        for col in factors:
            branches.append(
                f"SELECT '{col}' AS factor,"
                f" round(corr(f.{col}, o.ret_5d), 4) AS corr_ret5d,"
                f" round(avg(f.{col}), 2) AS global_mean,"
                f" round(avgIf(f.{col}, o.hit_5pct_bull = 1), 2) AS mean_on_5pct_bull,"
                f" round(avgIf(f.{col}, o.hit_5pct_bear = 1), 2) AS mean_on_5pct_bear"
                f" FROM fno_historical_features AS f"
                f" INNER JOIN fno_outcome_labels AS o"
                f" ON f.symbol = o.symbol AND f.trade_date = o.trade_date"
            )
        inner = "\nUNION ALL\n".join(branches)
        sql = f"SELECT * FROM (\n{inner}\n) ORDER BY abs(corr_ret5d) DESC"
        return await self._query(sql)


# ── Module-level singleton ────────────────────────────────────────────────────
_client: FnOClickHouseClient | None = None


def get_fno_ch_client() -> FnOClickHouseClient:
    global _client
    if _client is None:
        _client = FnOClickHouseClient()
    return _client
