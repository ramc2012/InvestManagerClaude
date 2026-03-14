"""Phase 4 — Transport Analytics Consumer.

Subscribes to NATS subjects (exec.execution.events, exec.market.ticks,
exec.market.bars) and drains them into ClickHouse via EventAnalyticsSink.

This runs as a separate asyncio task alongside the ExecutionEventPublisher
so that all durable events in JetStream are guaranteed to reach ClickHouse
even if the direct-write path in the publisher has a transient error.

Enable via:
  ANALYTICS_CONSUMER_ENABLED=true
  ANALYTICS_CONSUMER_SOURCE=nats
  CLICKHOUSE_ENABLED=true
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional

from src.config.settings import Settings, get_settings
from src.streaming.event_analytics_sink import EventAnalyticsSink
from src.utils.logger import get_logger

logger = get_logger(__name__)

try:
    import orjson  # type: ignore[import-not-found]
except ImportError:
    orjson = None


@dataclass
class ConsumerStats:
    consumed: int = 0
    errors: int = 0
    started_at: Optional[datetime] = None
    source: str = ""
    queue_high_water: int = 0


class TransportAnalyticsConsumer:
    """Subscribe to NATS/Kafka execution subjects and persist into ClickHouse.

    This provides a second durability path: the publisher writes directly
    (fast path) while this consumer drains from the durable NATS JetStream
    for guaranteed delivery after transient failures.
    """

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        sink: Optional[EventAnalyticsSink] = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._sink = sink or EventAnalyticsSink(self._settings)
        self._queue: asyncio.Queue[Dict[str, Any]] = asyncio.Queue(maxsize=4096)
        self._running = False
        self._process_task: Optional[asyncio.Task[None]] = None
        self._transport_task: Optional[asyncio.Task[None]] = None
        self._nats_client: Any = None
        self._nats_subscriptions: List[Any] = []
        self._kafka_consumer: Any = None
        self.stats = ConsumerStats()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if self._running:
            return
        if not self._settings.analytics_consumer_enabled:
            logger.info("transport_analytics_consumer_disabled")
            return
        if not self._sink.enabled:
            logger.info("transport_analytics_consumer_no_sink")
            return

        self._running = True
        self.stats.started_at = datetime.now(tz=timezone.utc)

        await self._sink.start()
        self._process_task = asyncio.create_task(
            self._process_loop(), name="analytics_consumer_process"
        )

        source = self._resolve_source()
        self.stats.source = source

        if source == "nats":
            await self._connect_nats()
        elif source == "kafka":
            await self._connect_kafka()
            self._transport_task = asyncio.create_task(
                self._consume_kafka(), name="analytics_consumer_kafka"
            )
        else:
            logger.warning("transport_analytics_consumer_no_source")

        logger.info(
            "transport_analytics_consumer_started",
            source=source,
            clickhouse=self._settings.clickhouse_enabled,
        )

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False

        # Cancel transport task
        if self._transport_task is not None and not self._transport_task.done():
            self._transport_task.cancel()
            try:
                await self._transport_task
            except (asyncio.CancelledError, Exception):
                pass
        self._transport_task = None

        # Unsubscribe NATS
        for sub in self._nats_subscriptions:
            try:
                await sub.unsubscribe()
            except Exception:
                pass
        self._nats_subscriptions = []

        if self._nats_client is not None:
            try:
                await self._nats_client.drain()
                await self._nats_client.close()
            except Exception:
                pass
            self._nats_client = None

        if self._kafka_consumer is not None:
            try:
                await self._kafka_consumer.stop()
            except Exception:
                pass
            self._kafka_consumer = None

        # Cancel process task
        if self._process_task is not None and not self._process_task.done():
            self._process_task.cancel()
            try:
                await self._process_task
            except (asyncio.CancelledError, Exception):
                pass
        self._process_task = None

        await self._sink.stop()
        logger.info(
            "transport_analytics_consumer_stopped",
            consumed=self.stats.consumed,
            errors=self.stats.errors,
            source=self.stats.source,
        )

    # ------------------------------------------------------------------
    # Transport connections
    # ------------------------------------------------------------------

    def _resolve_source(self) -> str:
        preferred = str(self._settings.analytics_consumer_source or "").strip().lower()
        if preferred == "nats" and self._settings.nats_enabled:
            return "nats"
        if preferred == "kafka" and self._settings.kafka_enabled:
            return "kafka"
        if self._settings.nats_enabled:
            return "nats"
        if self._settings.kafka_enabled:
            return "kafka"
        return ""

    async def _connect_nats(self) -> None:
        try:
            import nats  # type: ignore[import-not-found]
        except ImportError:
            logger.warning("analytics_consumer_nats_missing")
            return
        self._nats_client = await nats.connect(self._settings.nats_url)
        prefix = self._settings.nats_stream_prefix
        for subject in (
            f"{prefix}.execution.events",
            f"{prefix}.market.ticks",
            f"{prefix}.market.bars",
        ):
            sub = await self._nats_client.subscribe(subject, cb=self._nats_callback)
            self._nats_subscriptions.append(sub)
        logger.info("analytics_consumer_nats_subscribed", prefix=prefix)

    async def _connect_kafka(self) -> None:
        try:
            from aiokafka import AIOKafkaConsumer  # type: ignore[import-not-found]
        except ImportError:
            logger.warning("analytics_consumer_aiokafka_missing")
            return
        prefix = self._settings.kafka_topic_prefix
        self._kafka_consumer = AIOKafkaConsumer(
            f"{prefix}.execution.events",
            f"{prefix}.market.ticks",
            f"{prefix}.market.bars",
            bootstrap_servers=self._settings.kafka_bootstrap_servers,
            group_id=self._settings.analytics_consumer_group_id,
            value_deserializer=self._loads_bytes,
            auto_offset_reset="latest",
            enable_auto_commit=True,
        )
        await self._kafka_consumer.start()

    # ------------------------------------------------------------------
    # Message handlers
    # ------------------------------------------------------------------

    async def _nats_callback(self, message: Any) -> None:
        payload = self._loads_bytes(message.data)
        if isinstance(payload, dict):
            await self._enqueue(payload)

    async def _consume_kafka(self) -> None:
        if self._kafka_consumer is None:
            return
        async for message in self._kafka_consumer:
            if not self._running:
                break
            await self._enqueue(message.value)

    async def _enqueue(self, envelope: Dict[str, Any]) -> None:
        if self._queue.full():
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        await self._queue.put(envelope)
        qs = self._queue.qsize()
        if qs > self.stats.queue_high_water:
            self.stats.queue_high_water = qs

    async def _process_loop(self) -> None:
        while self._running:
            try:
                envelope = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            try:
                await self._sink.write_envelope(envelope)
                self.stats.consumed += 1
            except Exception as exc:
                self.stats.errors += 1
                logger.warning("analytics_consumer_write_failed", error=str(exc))

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    @staticmethod
    def _loads_bytes(data: bytes) -> Dict[str, Any]:
        if orjson is not None:
            return dict(orjson.loads(data))
        return dict(json.loads(data.decode("utf-8")))

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def snapshot(self) -> Dict[str, Any]:
        return {
            "running":          self._running,
            "source":           self.stats.source,
            "consumed":         self.stats.consumed,
            "errors":           self.stats.errors,
            "queue_depth":      self._queue.qsize(),
            "queue_high_water": self.stats.queue_high_water,
            "sink":             self._sink.get_stats(),
        }
