"""Phase 3 — Execution Event Publisher.

Fans out execution, tick, and bar-close events to NATS JetStream (and
optionally Kafka).  Three logical streams are published:

  {prefix}.execution.events  — agent signals, risk checks, order lifecycle
  {prefix}.market.ticks      — raw tick payloads from the Fyers data feed
  {prefix}.market.bars       — bar-close events produced by the tick aggregator

The prefix is driven by settings.nats_stream_prefix (``exec`` in
docker-compose, ``ai_trader`` for local dev).

Wired in main.py lifespan::

    publisher = ExecutionEventPublisher(
        settings=get_settings(),
        agent_event_bus=get_agent_event_bus(),
        tick_broker=get_runtime_manager().broker,
        candle_broker=get_candle_broker(),
    )
    await publisher.start()
    ...
    await publisher.stop()
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from src.agent.events import AgentEvent, AgentEventBus, AgentEventType
from src.config.settings import Settings, get_settings
from src.streaming.event_analytics_sink import EventAnalyticsSink
from src.utils.logger import get_logger

logger = get_logger(__name__)

try:
    import orjson  # type: ignore[import-not-found]
except ImportError:
    orjson = None

# Agent events forwarded to the event backbone.
_EXECUTION_AGENT_EVENTS = {
    AgentEventType.SIGNAL_GENERATED,
    AgentEventType.RISK_CHECK_PASSED,
    AgentEventType.RISK_CHECK_FAILED,
    AgentEventType.ORDER_PLACING,
    AgentEventType.ORDER_PLACED,
    AgentEventType.ORDER_FILLED,
    AgentEventType.ORDER_REJECTED,
    AgentEventType.POSITION_OPENED,
    AgentEventType.POSITION_CLOSED,
    AgentEventType.POSITION_UPDATE,
    AgentEventType.THINKING,  # observation summaries
}


def _infer_market(symbol: str) -> str:
    if symbol.startswith(("NSE:", "BSE:")):
        return "NSE"
    if symbol.startswith("CRYPTO:"):
        return "CRYPTO"
    if symbol.startswith("US:"):
        return "US"
    return "UNKNOWN"


@dataclass
class PublisherStats:
    published_events: int = 0
    dropped_events: int = 0
    errors: int = 0
    nats_connected: bool = False
    kafka_connected: bool = False
    started_at: Optional[datetime] = None
    subjects_published: Dict[str, int] = field(default_factory=dict)


class ExecutionEventPublisher:
    """Fan-out execution and market-stream events to NATS JetStream / Kafka.

    All three source streams are optional — the publisher degrades
    gracefully when any broker is ``None`` or a transport fails to connect.
    """

    def __init__(
        self,
        *,
        settings: Optional[Settings] = None,
        agent_event_bus: Optional[AgentEventBus] = None,
        tick_broker: Any = None,    # TickStreamBroker | None
        candle_broker: Any = None,  # TickStreamBroker | None (fed by bar-close cb)
    ) -> None:
        self._settings = settings or get_settings()
        self._agent_event_bus = agent_event_bus
        self._tick_broker = tick_broker
        self._candle_broker = candle_broker

        self._running = False
        self._queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=4096)

        self._agent_subscription: Optional[asyncio.Queue[AgentEvent]] = None
        self._tick_subscription: Optional[asyncio.Queue[dict[str, Any]]] = None
        self._candle_subscription: Optional[asyncio.Queue[dict[str, Any]]] = None

        self._agent_task: Optional[asyncio.Task[None]] = None
        self._tick_task: Optional[asyncio.Task[None]] = None
        self._candle_task: Optional[asyncio.Task[None]] = None
        self._publish_task: Optional[asyncio.Task[None]] = None

        self._nats_client: Any = None
        self._nats_js: Any = None        # JetStream context
        self._kafka_producer: Any = None
        self._analytics_sink: EventAnalyticsSink = EventAnalyticsSink(self._settings)

        self.stats = PublisherStats()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self.stats.started_at = datetime.now(tz=timezone.utc)

        await self._connect_backends()

        if self._agent_event_bus is not None:
            self._agent_subscription = self._agent_event_bus.subscribe(maxsize=512)
            self._agent_task = asyncio.create_task(
                self._consume_agent_events(), name="exec_pub_agent"
            )
        if self._tick_broker is not None:
            self._tick_subscription = self._tick_broker.subscribe("*")
            self._tick_task = asyncio.create_task(
                self._consume_tick_events(), name="exec_pub_ticks"
            )
        if self._candle_broker is not None:
            self._candle_subscription = self._candle_broker.subscribe("*")
            self._candle_task = asyncio.create_task(
                self._consume_candle_events(), name="exec_pub_candles"
            )

        self._publish_task = asyncio.create_task(
            self._publish_loop(), name="exec_pub_loop"
        )
        logger.info(
            "execution_event_publisher_started",
            nats=self.stats.nats_connected,
            kafka=self.stats.kafka_connected,
            tick_feed=self._tick_broker is not None,
            candle_feed=self._candle_broker is not None,
        )

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False

        # Unsubscribe source streams
        if self._agent_subscription is not None and self._agent_event_bus is not None:
            try:
                self._agent_event_bus.unsubscribe(self._agent_subscription)
            except Exception:
                pass
            self._agent_subscription = None
        if self._tick_subscription is not None and self._tick_broker is not None:
            try:
                self._tick_broker.unsubscribe("*", self._tick_subscription)
            except Exception:
                pass
            self._tick_subscription = None
        if self._candle_subscription is not None and self._candle_broker is not None:
            try:
                self._candle_broker.unsubscribe("*", self._candle_subscription)
            except Exception:
                pass
            self._candle_subscription = None

        # Cancel background tasks
        for task in (self._agent_task, self._tick_task, self._candle_task, self._publish_task):
            if task is not None and not task.done():
                task.cancel()
        for task in (self._agent_task, self._tick_task, self._candle_task, self._publish_task):
            if task is not None:
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
        self._agent_task = None
        self._tick_task = None
        self._candle_task = None
        self._publish_task = None

        await self._close_backends()
        logger.info(
            "execution_event_publisher_stopped",
            published=self.stats.published_events,
            dropped=self.stats.dropped_events,
            errors=self.stats.errors,
        )

    # ------------------------------------------------------------------
    # Consumer tasks
    # ------------------------------------------------------------------

    async def _consume_agent_events(self) -> None:
        assert self._agent_subscription is not None
        while self._running:
            try:
                event: AgentEvent = await asyncio.wait_for(
                    self._agent_subscription.get(), timeout=2.0
                )
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            if event.event_type not in _EXECUTION_AGENT_EVENTS:
                continue
            await self._enqueue(self._agent_envelope(event))

    async def _consume_tick_events(self) -> None:
        assert self._tick_subscription is not None
        while self._running:
            try:
                payload = await asyncio.wait_for(
                    self._tick_subscription.get(), timeout=2.0
                )
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            await self._enqueue(self._tick_envelope(payload))

    async def _consume_candle_events(self) -> None:
        assert self._candle_subscription is not None
        while self._running:
            try:
                payload = await asyncio.wait_for(
                    self._candle_subscription.get(), timeout=2.0
                )
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            await self._enqueue(self._candle_envelope(payload))

    # ------------------------------------------------------------------
    # Publish loop
    # ------------------------------------------------------------------

    async def _enqueue(self, envelope: dict[str, Any]) -> None:
        """Drop oldest entry when queue is full (back-pressure relief)."""
        if self._queue.full():
            try:
                self._queue.get_nowait()
                self.stats.dropped_events += 1
            except asyncio.QueueEmpty:
                pass
        try:
            self._queue.put_nowait(envelope)
        except asyncio.QueueFull:
            self.stats.dropped_events += 1

    async def _publish_loop(self) -> None:
        while self._running:
            try:
                envelope = await asyncio.wait_for(self._queue.get(), timeout=1.0)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            try:
                await self._publish_envelope(envelope)
                self.stats.published_events += 1
                subj = str(envelope.get("_subject_used", "unknown"))
                self.stats.subjects_published[subj] = (
                    self.stats.subjects_published.get(subj, 0) + 1
                )
            except Exception as exc:
                self.stats.errors += 1
                logger.warning(
                    "exec_event_publish_failed",
                    error=str(exc),
                    event_type=envelope.get("event_type"),
                )

    async def _publish_envelope(self, envelope: dict[str, Any]) -> None:
        stream = str(envelope.get("stream", "execution"))
        nats_subject = self._nats_subject(stream)
        data = self._dumps_bytes({k: v for k, v in envelope.items() if not k.startswith("_")})

        tasks = []
        if self._nats_client is not None:
            ctx = self._nats_js if self._nats_js is not None else self._nats_client
            tasks.append(asyncio.create_task(ctx.publish(nats_subject, data)))
        if self._kafka_producer is not None:
            kafka_topic = self._kafka_topic(stream)
            tasks.append(asyncio.create_task(
                self._kafka_producer.send_and_wait(kafka_topic, envelope)
            ))
        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for r in results:
                if isinstance(r, Exception):
                    raise r

        # Phase 4: direct-write to ClickHouse (non-blocking, best-effort)
        if self._settings.event_direct_analytics_write_enabled and self._analytics_sink.enabled:
            try:
                await self._analytics_sink.write_envelope(envelope)
            except Exception as exc:
                logger.debug("exec_event_analytics_write_failed", error=str(exc))

        envelope["_subject_used"] = nats_subject  # for stats tracking

    # ------------------------------------------------------------------
    # Transport connections
    # ------------------------------------------------------------------

    async def _connect_backends(self) -> None:
        if self._settings.nats_enabled:
            try:
                await self._connect_nats()
            except Exception as exc:
                logger.warning("exec_event_nats_connect_failed", error=str(exc))
        if self._settings.kafka_enabled:
            try:
                await self._connect_kafka()
            except Exception as exc:
                logger.warning("exec_event_kafka_connect_failed", error=str(exc))
        # Phase 4: direct-write analytics sink (ClickHouse)
        if self._settings.event_direct_analytics_write_enabled and self._analytics_sink.enabled:
            try:
                await self._analytics_sink.start()
                logger.info("exec_event_analytics_sink_started")
            except Exception as exc:
                logger.warning("exec_event_analytics_sink_start_failed", error=str(exc))

    async def _close_backends(self) -> None:
        if self._nats_client is not None:
            try:
                await self._nats_client.drain()
            except Exception:
                pass
            try:
                await self._nats_client.close()
            except Exception:
                pass
            self._nats_client = None
            self._nats_js = None
            self.stats.nats_connected = False
        if self._kafka_producer is not None:
            try:
                await self._kafka_producer.stop()
            except Exception:
                pass
            self._kafka_producer = None
            self.stats.kafka_connected = False
        # Phase 4: stop analytics sink
        try:
            await self._analytics_sink.stop()
        except Exception:
            pass

    async def _connect_nats(self) -> None:
        try:
            import nats  # type: ignore[import-not-found]
        except ImportError:
            logger.warning("nats_py_missing", hint="pip install nats-py")
            return
        self._nats_client = await nats.connect(self._settings.nats_url)
        # Try JetStream context (requires server started with -js flag).
        try:
            self._nats_js = self._nats_client.jetstream()
            await self._ensure_nats_streams()
        except Exception as exc:
            logger.warning("nats_jetstream_unavailable", error=str(exc))
            self._nats_js = None
        self.stats.nats_connected = True
        logger.info("exec_event_nats_connected", url=self._settings.nats_url)

    async def _ensure_nats_streams(self) -> None:
        """Idempotently create the three JetStream streams we publish to."""
        if self._nats_js is None:
            return
        prefix = self._settings.nats_stream_prefix
        desired = [
            ("EXEC_EVENTS", f"{prefix}.execution.events", 100_000),
            ("EXEC_TICKS",  f"{prefix}.market.ticks",     1_000_000),
            ("EXEC_BARS",   f"{prefix}.market.bars",       500_000),
        ]
        for name, subject, max_msgs in desired:
            try:
                await self._nats_js.find_stream(name)  # exists?
            except Exception:
                try:
                    from nats.js.api import StreamConfig  # type: ignore[import-not-found]
                    await self._nats_js.add_stream(
                        StreamConfig(name=name, subjects=[subject], max_msgs=max_msgs)
                    )
                    logger.info("nats_stream_created", name=name, subject=subject)
                except Exception as exc:
                    logger.debug("nats_stream_create_failed", name=name, error=str(exc))

    async def _connect_kafka(self) -> None:
        try:
            from aiokafka import AIOKafkaProducer  # type: ignore[import-not-found]
        except ImportError:
            logger.warning("aiokafka_missing", hint="pip install aiokafka")
            return
        producer = AIOKafkaProducer(
            bootstrap_servers=self._settings.kafka_bootstrap_servers,
            value_serializer=self._dumps_bytes,
        )
        await producer.start()
        self._kafka_producer = producer
        self.stats.kafka_connected = True
        logger.info(
            "exec_event_kafka_connected",
            servers=self._settings.kafka_bootstrap_servers,
        )

    # ------------------------------------------------------------------
    # Subject / topic helpers
    # ------------------------------------------------------------------

    def _nats_subject(self, stream: str) -> str:
        p = self._settings.nats_stream_prefix
        return {
            "execution":    f"{p}.execution.events",
            "market_ticks": f"{p}.market.ticks",
            "market_bars":  f"{p}.market.bars",
        }.get(stream, f"{p}.execution.events")

    def _kafka_topic(self, stream: str) -> str:
        p = self._settings.kafka_topic_prefix
        return {
            "execution":    f"{p}.execution.events",
            "market_ticks": f"{p}.market.ticks",
            "market_bars":  f"{p}.market.bars",
        }.get(stream, f"{p}.execution.events")

    # ------------------------------------------------------------------
    # Envelope builders
    # ------------------------------------------------------------------

    def _agent_envelope(self, event: AgentEvent) -> dict[str, Any]:
        meta = dict(event.metadata or {})
        symbol = str(meta.get("symbol") or "")
        return {
            "event_id":   event.event_id,
            "event_time": event.timestamp.astimezone(timezone.utc).isoformat(timespec="milliseconds"),
            "stream":     "execution",
            "source":     "agent",
            "event_type": event.event_type.value,
            "symbol":     symbol,
            "order_id":   str(meta.get("order_id") or ""),
            "trade_id":   str(meta.get("trade_id") or ""),
            "strategy":   str(meta.get("strategy") or ""),
            "market":     str(meta.get("market") or _infer_market(symbol)),
            "payload":    event.to_dict(),
        }

    @staticmethod
    def _tick_envelope(payload: dict[str, Any]) -> dict[str, Any]:
        symbol = str(payload.get("symbol") or "")
        ts = str(
            payload.get("timestamp")
            or datetime.now(tz=timezone.utc).isoformat(timespec="milliseconds")
        )
        return {
            "event_id":          f"tick-{symbol}-{ts}",
            "event_time":        ts,
            "stream":            "market_ticks",
            "source":            "tick_broker",
            "event_type":        "market_tick",
            "symbol":            symbol,
            "market":            _infer_market(symbol),
            "ltp":               float(payload.get("ltp") or 0.0),
            "bid":               payload.get("bid"),
            "ask":               payload.get("ask"),
            "volume":            int(payload.get("volume") or 0),
            "cumulative_volume": payload.get("cumulative_volume"),
            "payload":           payload,
        }

    @staticmethod
    def _candle_envelope(payload: dict[str, Any]) -> dict[str, Any]:
        symbol = str(payload.get("symbol") or "")
        tf = str(payload.get("timeframe") or "")
        ts = str(
            payload.get("timestamp")
            or datetime.now(tz=timezone.utc).isoformat(timespec="milliseconds")
        )
        return {
            "event_id":   f"bar-{symbol}-{tf}-{ts}",
            "event_time": ts,
            "stream":     "market_bars",
            "source":     "candle_broker",
            "event_type": "market_bar",
            "symbol":     symbol,
            "market":     _infer_market(symbol),
            "timeframe":  tf,
            "open":       float(payload.get("open") or 0.0),
            "high":       float(payload.get("high") or 0.0),
            "low":        float(payload.get("low") or 0.0),
            "close":      float(payload.get("close") or 0.0),
            "volume":     int(payload.get("volume") or 0),
            "payload":    payload,
        }

    # ------------------------------------------------------------------
    # Serialisation
    # ------------------------------------------------------------------

    def _dumps_bytes(self, obj: Any) -> bytes:
        if orjson is not None:
            return orjson.dumps(obj, default=str)
        import json
        return json.dumps(obj, default=str).encode()

    # ------------------------------------------------------------------
    # Stats
    # ------------------------------------------------------------------

    def get_stats(self) -> dict[str, Any]:
        return {
            "running":        self._running,
            "nats_connected": self.stats.nats_connected,
            "kafka_connected": self.stats.kafka_connected,
            "published":      self.stats.published_events,
            "dropped":        self.stats.dropped_events,
            "errors":         self.stats.errors,
            "queue_depth":    self._queue.qsize(),
            "subjects":       dict(self.stats.subjects_published),
            "started_at":     self.stats.started_at.isoformat() if self.stats.started_at else None,
            "analytics_sink": self._analytics_sink.get_stats(),
        }
