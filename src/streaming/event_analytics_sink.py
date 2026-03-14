"""Phase 4 — Event Analytics Sink.

Writes normalised event envelopes into ClickHouse (HTTP interface).
Called either directly from the ExecutionEventPublisher (direct-write mode,
``event_direct_analytics_write_enabled=true``) or from the
TransportAnalyticsConsumer (NATS subscriber mode).

Tables created automatically on first start:

  invest_manager.execution_events  — agent signals, orders, fills
  invest_manager.market_ticks      — raw tick payloads
  invest_manager.market_bars       — bar-close OHLCV
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any, Dict, Optional

import httpx

from src.config.settings import Settings, get_settings
from src.utils.logger import get_logger

logger = get_logger(__name__)

try:
    import orjson  # type: ignore[import-not-found]
except ImportError:
    orjson = None


@dataclass
class EventAnalyticsSinkStats:
    written: int = 0
    errors: int = 0
    started: bool = False


class EventAnalyticsSink:
    """Write normalised envelopes into ClickHouse analytics backend."""

    def __init__(self, settings: Optional[Settings] = None) -> None:
        self._settings = settings or get_settings()
        self._http_client: Optional[httpx.AsyncClient] = None
        self._started = False
        self.stats = EventAnalyticsSinkStats()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if self._started or not self.enabled:
            return
        if self._settings.clickhouse_enabled:
            self._http_client = httpx.AsyncClient(
                timeout=httpx.Timeout(5.0, connect=2.0)
            )
            try:
                await self._ensure_clickhouse_tables()
                logger.info(
                    "analytics_sink_clickhouse_ready",
                    url=self._settings.clickhouse_http_url,
                    database=self._settings.clickhouse_database,
                )
            except Exception as exc:
                logger.warning("analytics_sink_clickhouse_init_failed", error=str(exc))
        self._started = True
        self.stats.started = True

    async def stop(self) -> None:
        if self._http_client is not None:
            try:
                await self._http_client.aclose()
            except Exception:
                pass
            self._http_client = None
        self._started = False
        self.stats.started = False

    @property
    def enabled(self) -> bool:
        return bool(self._settings.clickhouse_enabled)

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    async def write_envelope(self, envelope: Dict[str, Any]) -> None:
        """Write one normalised envelope into the appropriate ClickHouse table."""
        if not self.enabled or not self._started:
            return
        try:
            if self._settings.clickhouse_enabled:
                await self._write_clickhouse(envelope)
            self.stats.written += 1
        except Exception as exc:
            self.stats.errors += 1
            raise exc

    # ------------------------------------------------------------------
    # ClickHouse DDL
    # ------------------------------------------------------------------

    async def _ensure_clickhouse_tables(self) -> None:
        if self._http_client is None:
            return
        db = self._settings.clickhouse_database
        await self._ch_exec(f"CREATE DATABASE IF NOT EXISTS {db}")

        execution_ddl = f"""
        CREATE TABLE IF NOT EXISTS {db}.execution_events (
            event_time  DateTime64(3, 'UTC'),
            event_date  Date,
            event_id    String,
            source      LowCardinality(String),
            event_type  LowCardinality(String),
            symbol      String,
            order_id    String,
            trade_id    String,
            strategy    String,
            market      LowCardinality(String),
            payload     String
        ) ENGINE = MergeTree
        PARTITION BY toYYYYMM(event_date)
        ORDER BY (event_date, event_type, symbol, event_time)
        TTL event_date + INTERVAL 90 DAY
        """
        market_ticks_ddl = f"""
        CREATE TABLE IF NOT EXISTS {db}.market_ticks (
            event_time        DateTime64(3, 'UTC'),
            event_date        Date,
            symbol            String,
            market            LowCardinality(String),
            ltp               Float64,
            bid               Nullable(Float64),
            ask               Nullable(Float64),
            volume            Int64,
            cumulative_volume Nullable(Int64),
            payload           String
        ) ENGINE = MergeTree
        PARTITION BY toYYYYMM(event_date)
        ORDER BY (event_date, symbol, event_time)
        TTL event_date + INTERVAL 7 DAY
        """
        market_bars_ddl = f"""
        CREATE TABLE IF NOT EXISTS {db}.market_bars (
            event_time DateTime64(3, 'UTC'),
            event_date Date,
            symbol     String,
            market     LowCardinality(String),
            timeframe  LowCardinality(String),
            open       Float64,
            high       Float64,
            low        Float64,
            close      Float64,
            volume     Int64,
            payload    String
        ) ENGINE = MergeTree
        PARTITION BY toYYYYMM(event_date)
        ORDER BY (event_date, symbol, timeframe, event_time)
        TTL event_date + INTERVAL 30 DAY
        """
        for ddl in (execution_ddl, market_ticks_ddl, market_bars_ddl):
            await self._ch_exec(ddl)

    async def _ch_exec(self, query: str) -> None:
        """Execute a ClickHouse DDL or query via HTTP."""
        if self._http_client is None:
            return
        response = await self._http_client.post(
            self._settings.clickhouse_http_url,
            params={"query": query},
            auth=(self._settings.clickhouse_user, self._settings.clickhouse_password or ""),
        )
        response.raise_for_status()

    # ------------------------------------------------------------------
    # ClickHouse row writes
    # ------------------------------------------------------------------

    async def _write_clickhouse(self, envelope: Dict[str, Any]) -> None:
        if self._http_client is None:
            return
        db = self._settings.clickhouse_database
        stream = str(envelope.get("stream") or "execution")

        if stream == "market_ticks":
            row: Dict[str, Any] = {
                "event_time":        EventAnalyticsSink._normalize_ts(str(envelope.get("event_time") or "")),
                "event_date":        str(envelope.get("event_time") or "")[:10],
                "symbol":            envelope.get("symbol", ""),
                "market":            envelope.get("market", ""),
                "ltp":               float(envelope.get("ltp") or 0.0),
                "bid":               envelope.get("bid"),
                "ask":               envelope.get("ask"),
                "volume":            int(envelope.get("volume") or 0),
                "cumulative_volume": envelope.get("cumulative_volume"),
                "payload":           self._dumps_text(envelope.get("payload", {})),
            }
            table = "market_ticks"
        elif stream == "market_bars":
            row = {
                "event_time": EventAnalyticsSink._normalize_ts(str(envelope.get("event_time") or "")),
                "event_date": str(envelope.get("event_time") or "")[:10],
                "symbol":     envelope.get("symbol", ""),
                "market":     envelope.get("market", ""),
                "timeframe":  envelope.get("timeframe", ""),
                "open":       float(envelope.get("open") or 0.0),
                "high":       float(envelope.get("high") or 0.0),
                "low":        float(envelope.get("low") or 0.0),
                "close":      float(envelope.get("close") or 0.0),
                "volume":     int(envelope.get("volume") or 0),
                "payload":    self._dumps_text(envelope.get("payload", {})),
            }
            table = "market_bars"
        else:
            row = {
                "event_time": EventAnalyticsSink._normalize_ts(str(envelope.get("event_time") or "")),
                "event_date": str(envelope.get("event_time") or "")[:10],
                "event_id":   envelope.get("event_id", ""),
                "source":     envelope.get("source", ""),
                "event_type": envelope.get("event_type", ""),
                "symbol":     envelope.get("symbol", ""),
                "order_id":   envelope.get("order_id", ""),
                "trade_id":   envelope.get("trade_id", ""),
                "strategy":   envelope.get("strategy", ""),
                "market":     envelope.get("market", ""),
                "payload":    self._dumps_text(envelope.get("payload", {})),
            }
            table = "execution_events"

        response = await self._http_client.post(
            self._settings.clickhouse_http_url,
            params={"query": f"INSERT INTO {db}.{table} FORMAT JSONEachRow"},
            content=self._dumps_bytes(row),
            auth=(self._settings.clickhouse_user, self._settings.clickhouse_password or ""),
        )
        response.raise_for_status()

    # ------------------------------------------------------------------
    # Serialisation helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _normalize_ts(ts: str) -> str:
        """Convert ISO 8601 timestamp to ClickHouse-compatible format.

        ClickHouse DateTime64 accepts ``YYYY-MM-DD HH:MM:SS.mmm`` but may
        reject the ``+00:00`` UTC offset suffix in older builds.
        """
        if not ts:
            return "1970-01-01 00:00:00.000"
        # Replace T with space, strip timezone offset / Z suffix
        ts = ts.replace("T", " ")
        for suffix in ("+00:00", "-00:00", "Z"):
            ts = ts.replace(suffix, "")
        # Truncate to millisecond precision (23 chars: YYYY-MM-DD HH:MM:SS.mmm)
        if "." in ts:
            date_part, frac = ts.rsplit(".", 1)
            ts = f"{date_part}.{frac[:3]:0<3}"
        return ts[:23]

    @staticmethod
    def _dumps_bytes(obj: Any) -> bytes:
        if orjson is not None:
            return orjson.dumps(obj, default=str)
        return json.dumps(obj, separators=(",", ":"), default=str).encode("utf-8")

    @staticmethod
    def _dumps_text(obj: Any) -> str:
        if orjson is not None:
            return orjson.dumps(obj, default=str).decode("utf-8")
        return json.dumps(obj, separators=(",", ":"), default=str)

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def get_stats(self) -> Dict[str, Any]:
        return {
            "started":   self._started,
            "enabled":   self.enabled,
            "written":   self.stats.written,
            "errors":    self.stats.errors,
            "clickhouse": self._settings.clickhouse_enabled,
            "database":  self._settings.clickhouse_database,
        }
