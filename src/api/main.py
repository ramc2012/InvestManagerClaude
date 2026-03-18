"""FastAPI application entry point for the Nifty AI Trader data API."""

import asyncio
from contextlib import asynccontextmanager
from typing import Any, AsyncGenerator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from datetime import datetime, timedelta, timezone

from src.api.dependencies import (
    get_analytics_consumer,
    get_execution_event_publisher,
    get_fractal_scan_notifier,
    get_fyers_client,
    get_runtime_manager,
    get_telegram_notifier,
    get_tick_aggregator,
    get_trading_agent,
    reset_analytics_consumer,
    reset_execution_event_publisher,
)
from src.api.routes.backtest import router as backtest_router
from src.api.routes.market_data import router as market_data_router
from src.api.routes.monitoring import router as monitoring_router
from src.api.routes.options import router as options_router
from src.api.routes.risk import router as risk_router
from src.api.routes.strategies import router as strategies_router
from src.api.routes.trading import router as trading_router
from src.api.routes.auth import router as auth_router
from src.api.routes.websocket import router as websocket_router
from src.api.routes.watchlist import router as watchlist_router, warm_global_watchlist_cache
from src.api.routes.rrg import router as rrg_router
from src.api.routes.tpo import router as tpo_router
from src.api.routes.atr import router as atr_router
from src.api.routes.analytics import router as analytics_router
from src.api.routes.orderflow import router as orderflow_router
from src.api.routes.oi_analysis import router as oi_router
from src.api.routes.money_flow import router as money_flow_router
from src.api.routes.crypto_flow import router as crypto_flow_router
from src.api.routes.history import router as history_router
from src.api.routes.agent import router as agent_router
from src.api.routes.fractal_profile import router as fractal_profile_router
from src.api.routes.scanner import router as scanner_router
from src.api.routes.telemetry import router as telemetry_router
from src.api.routes.trade_probables import router as trade_probables_router
from src.api.routes.fno_research import router as fno_research_router
from src.config.constants import (
    API_V1_PREFIX,
    ALL_TIMEFRAMES,
    ALL_WATCHLIST_SYMBOLS,
    FYERS_RESOLUTION_MAP,
)
from src.config.settings import get_settings
from src.database.connection import apply_runtime_migrations, dispose_engine, get_engine
from src.data.auto_collector import start_auto_collection
from src.data.ohlc_cache import get_ohlc_cache
from src.utils.logger import get_logger, setup_logging

logger = get_logger(__name__)


# ── Prioritised timeframes for cache warmup (most-used first) ─────────────────
_WARM_TIMEFRAMES = ["5", "15", "D", "60", "30", "1", "3", "W", "M"]
# Only go back this many days per timeframe during startup warmup
_WARMUP_DAYS: dict[str, int] = {
    "1": 5, "3": 10, "5": 30, "15": 45, "30": 60,
    "60": 90, "D": 365, "W": 730, "M": 1825,
}


async def _warm_ohlc_cache() -> None:
    """Load recent OHLC from DB into the in-memory cache at startup.

    Strategy:
    1. Small delay so the DB engine / pool is ready.
    2. Query DB for all symbols × timeframes.
    3. For any (symbol, timeframe) pair with no DB data, try Fyers REST API.
    4. Call cache.warm_up() with the consolidated dict.
    """
    await asyncio.sleep(5)          # let DB pool warm up first
    from src.database.connection import get_session_factory
    from src.database.operations import get_ohlc_candles

    cache = get_ohlc_cache()
    factory = get_session_factory()
    now = datetime.utcnow()

    data: dict = {}
    session = factory()
    try:
        for symbol in ALL_WATCHLIST_SYMBOLS:
            data[symbol] = {}
            for tf in _WARM_TIMEFRAMES:
                days = _WARMUP_DAYS.get(tf, 60)
                start = now - timedelta(days=days)
                try:
                    rows = await get_ohlc_candles(
                        session, symbol, tf, start, now, limit=2000
                    )
                    if rows:
                        data[symbol][tf] = [
                            {
                                "timestamp": (
                                    r.timestamp.replace(tzinfo=timezone.utc).isoformat()
                                    if r.timestamp.tzinfo is None
                                    else r.timestamp.astimezone(timezone.utc).isoformat()
                                ),
                                "open": float(r.open),
                                "high": float(r.high),
                                "low": float(r.low),
                                "close": float(r.close),
                                "volume": r.volume,
                            }
                            for r in rows
                        ]
                except Exception as exc:
                    logger.warning(
                        "cache_warm_db_error",
                        symbol=symbol,
                        tf=tf,
                        error=str(exc),
                    )
    finally:
        await session.close()

    # Fill gaps from Fyers API where DB returned nothing
    try:
        fyers = get_fyers_client()
        if fyers.is_authenticated:
            for symbol in ALL_WATCHLIST_SYMBOLS:
                for tf in _WARM_TIMEFRAMES:
                    if data.get(symbol, {}).get(tf):
                        continue          # already have data from DB
                    days = _WARMUP_DAYS.get(tf, 30)
                    start = now - timedelta(days=days)
                    try:
                        raw = await asyncio.to_thread(
                            lambda s=symbol, t=tf, sd=start: fyers.get_history(
                                symbol=s,
                                resolution=t,
                                range_from=sd.strftime("%Y-%m-%d"),
                                range_to=now.strftime("%Y-%m-%d"),
                            )
                        )
                        if raw and raw.get("candles"):
                            data.setdefault(symbol, {})[tf] = [
                                {
                                    "timestamp": datetime.fromtimestamp(
                                        row[0],
                                        tz=timezone.utc,
                                    ).isoformat(),
                                    "open": float(row[1]),
                                    "high": float(row[2]),
                                    "low": float(row[3]),
                                    "close": float(row[4]),
                                    "volume": int(row[5]),
                                }
                                for row in raw["candles"]
                            ]
                    except Exception as exc:
                        logger.debug(
                            "cache_warm_fyers_skip",
                            symbol=symbol,
                            tf=tf,
                            error=str(exc),
                        )
    except Exception as exc:
        logger.warning("cache_warm_fyers_client_error", error=str(exc))

    await cache.warm_up(data)


_lifespan_tasks: set[asyncio.Task] = set()


def _spawn_lifespan(coro: Any) -> asyncio.Task:
    """Create a background task with a strong reference so it won't be GC'd."""
    task = asyncio.create_task(coro)
    _lifespan_tasks.add(task)
    task.add_done_callback(_lifespan_tasks.discard)
    return task


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    """Application startup/shutdown lifecycle."""
    setup_logging()
    logger.info("app_starting")
    # Eagerly create the DB engine so connection issues surface early
    get_engine()
    await apply_runtime_migrations()

    # Warm in-memory OHLC cache (DB → Fyers fallback)
    _spawn_lifespan(_warm_ohlc_cache())
    # Start background data collectors and runtime services
    _spawn_lifespan(start_auto_collection())
    runtime_manager = get_runtime_manager()
    _spawn_lifespan(runtime_manager.start())
    _spawn_lifespan(warm_global_watchlist_cache())
    # Start real-time tick aggregator (footprint/orderflow)
    aggregator = get_tick_aggregator()
    _spawn_lifespan(aggregator.start())

    # Phase 3: Start execution event publisher (NATS JetStream fan-out).
    # get_candle_broker() wires the aggregator bar-close callback at creation time
    # so bar events start flowing immediately once the aggregator is running.
    async def _start_event_publisher() -> None:
        await asyncio.sleep(1)   # let aggregator begin before subscribing
        try:
            publisher = get_execution_event_publisher()
            await publisher.start()
            app.state.execution_event_publisher = publisher
            logger.info("execution_event_publisher_ready")
        except Exception as exc:
            logger.error("execution_event_publisher_start_failed", error=str(exc))

    _spawn_lifespan(_start_event_publisher())

    # Phase 4: Start NATS→ClickHouse analytics consumer (if enabled).
    async def _start_analytics_consumer() -> None:
        await asyncio.sleep(2)
        try:
            consumer = get_analytics_consumer()
            await consumer.start()
            app.state.analytics_consumer = consumer
        except Exception as exc:
            logger.error("analytics_consumer_start_failed", error=str(exc))

    _spawn_lifespan(_start_analytics_consumer())
    notifier = get_telegram_notifier()
    if notifier.is_configured:
        _spawn_lifespan(notifier.start())
    fractal_scan_notifier = get_fractal_scan_notifier()
    _spawn_lifespan(fractal_scan_notifier.start())

    settings = get_settings()
    if settings.agent_auto_start:
        async def _auto_start_agent() -> None:
            # Small delay so runtime/cache tasks begin first.
            await asyncio.sleep(2)
            try:
                agent = get_trading_agent()
                await agent.start()
                logger.info(
                    "agent_auto_start_enabled",
                    symbols=agent.config.symbols,
                    timeframe=agent.config.timeframe,
                    execution_timeframes=agent.config.execution_timeframes,
                    reference_timeframes=agent.config.reference_timeframes,
                    interval_seconds=agent.config.scan_interval_seconds,
                )
            except Exception as exc:
                logger.error("agent_auto_start_failed", error=str(exc))

        _spawn_lifespan(_auto_start_agent())

    # Phase 2: sub-second execution engine with Fyers order socket
    if settings.execution_engine_enabled:
        async def _start_execution_engine() -> None:
            await asyncio.sleep(3)  # let aggregator + agent settle
            try:
                from src.execution.async_order_gateway import AsyncOrderGateway
                from src.execution.execution_engine import ExecutionEngine

                agent = get_trading_agent()

                # Phase 2: proper AsyncOrderGateway with Fyers order socket
                gateway = AsyncOrderGateway(
                    fyers_client=agent.fyers_client if hasattr(agent, "fyers_client") else None,
                    order_manager=agent.order_manager,
                    position_manager=agent.position_manager if hasattr(agent, "position_manager") else None,
                    risk_manager=agent.risk_manager,
                    config=agent.config,
                    paper_mode=agent.order_manager.paper_mode,
                )

                strategies = list(agent.executor._strategies.values()) if hasattr(agent, "executor") else []

                from src.database.connection import get_session_factory
                session_factory = get_session_factory()

                exec_engine = ExecutionEngine(
                    aggregator=aggregator,
                    order_gateway=gateway,
                    strategies=strategies,
                    config=agent.config,
                    event_bus=agent.event_bus if hasattr(agent, "event_bus") else None,
                    session_factory=session_factory,
                )

                # Phase 2: extend to NSE + crypto when crypto_only=false
                if settings.execution_engine_crypto_only:
                    symbols = [
                        s for s in agent.config.symbols
                        if "CRYPTO:" in s or "BTC" in s or "ETH" in s or "USDT" in s
                    ]
                else:
                    # Include NSE + crypto; exclude US equities (no Fyers tick feed for US)
                    symbols = [
                        s for s in agent.config.symbols
                        if not s.startswith("US:")
                    ]

                if symbols:
                    await exec_engine.start(symbols)
                    app.state.execution_engine = exec_engine
                    logger.info("execution_engine_wired", symbols=symbols, phase=2)
                else:
                    logger.info("execution_engine_no_eligible_symbols")
            except Exception as exc:
                logger.error("execution_engine_start_failed", error=str(exc))

        _spawn_lifespan(_start_execution_engine())

    yield

    try:
        exec_engine = getattr(app.state, "execution_engine", None)
        if exec_engine is not None:
            await exec_engine.stop()
    except Exception:
        pass

    try:
        agent = get_trading_agent()
        await agent.stop()
    except Exception:
        pass

    try:
        notifier = get_telegram_notifier()
        await notifier.stop()
    except Exception:
        pass

    try:
        await fractal_scan_notifier.stop()
    except Exception:
        pass

    try:
        consumer = getattr(app.state, "analytics_consumer", None)
        if consumer is not None:
            await consumer.stop()
        reset_analytics_consumer()
    except Exception:
        pass

    try:
        publisher = getattr(app.state, "execution_event_publisher", None)
        if publisher is not None:
            await publisher.stop()
        reset_execution_event_publisher()
    except Exception:
        pass

    await runtime_manager.stop()
    await dispose_engine()
    logger.info("app_stopped")


def create_app() -> FastAPI:
    """Build and return the configured FastAPI application."""
    settings = get_settings()

    app = FastAPI(
        title="Nifty AI Trader API",
        description="Market data access and trading system API",
        version="0.1.0",
        lifespan=lifespan,
        debug=settings.app_debug,
    )

    # CORS
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"] if not settings.is_production else [],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Routes
    app.include_router(market_data_router, prefix=API_V1_PREFIX)
    app.include_router(trading_router, prefix=API_V1_PREFIX)
    app.include_router(strategies_router, prefix=API_V1_PREFIX)
    app.include_router(risk_router, prefix=API_V1_PREFIX)
    app.include_router(monitoring_router, prefix=API_V1_PREFIX)
    app.include_router(backtest_router, prefix=API_V1_PREFIX)
    app.include_router(websocket_router, prefix=API_V1_PREFIX)
    app.include_router(auth_router, prefix=API_V1_PREFIX)
    app.include_router(watchlist_router, prefix=API_V1_PREFIX)
    app.include_router(options_router, prefix=API_V1_PREFIX)
    app.include_router(rrg_router, prefix=API_V1_PREFIX)
    app.include_router(tpo_router, prefix=API_V1_PREFIX)
    app.include_router(atr_router, prefix=API_V1_PREFIX)
    app.include_router(analytics_router, prefix=API_V1_PREFIX)
    app.include_router(orderflow_router, prefix=API_V1_PREFIX)
    app.include_router(oi_router, prefix=API_V1_PREFIX)
    app.include_router(money_flow_router, prefix=API_V1_PREFIX)
    app.include_router(crypto_flow_router, prefix=API_V1_PREFIX)
    app.include_router(history_router, prefix=API_V1_PREFIX)
    app.include_router(scanner_router, prefix=API_V1_PREFIX)
    app.include_router(trade_probables_router, prefix=API_V1_PREFIX)
    app.include_router(fno_research_router, prefix=API_V1_PREFIX)
    app.include_router(fractal_profile_router, prefix=API_V1_PREFIX)
    app.include_router(agent_router, prefix=API_V1_PREFIX)
    app.include_router(telemetry_router, prefix=API_V1_PREFIX)

    return app


app = create_app()
