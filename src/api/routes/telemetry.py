"""Telemetry API routes — latency metrics for the execution lane.

Endpoints:
    GET /telemetry/latency          → p50/p99 latency snapshots for all trackers
    GET /telemetry/execution        → ExecutionEngine status + market profiles
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request

from src.telemetry.latency_tracker import all_snapshots
from src.utils.logger import get_logger

router = APIRouter(prefix="/telemetry", tags=["telemetry"])
logger = get_logger(__name__)


@router.get("/latency")
async def get_latency_metrics() -> dict[str, Any]:
    """Return p50/p99 latency snapshots for all global trackers.

    Latency contract:
      bar_to_signal p99 < 100ms
      signal_to_order p99 < 30ms
    """
    snapshots = all_snapshots()
    return {
        "status": "ok",
        "trackers": snapshots,
        "contracts": {
            "bar_to_signal_target_p99_ms": 100,
            "signal_to_order_target_p99_ms": 30,
        },
    }


@router.get("/execution")
async def get_execution_status(request: Request) -> dict[str, Any]:
    """Return ExecutionEngine status including active actors, market profiles, CVD."""
    exec_engine = getattr(request.app.state, "execution_engine", None)
    if exec_engine is None:
        return {
            "status": "not_running",
            "message": "ExecutionEngine not started. Set EXECUTION_ENGINE_ENABLED=true.",
        }

    return {
        "status": "running",
        "engine": exec_engine.status(),
        "market_profiles": exec_engine.market_profile_snapshots(),
        "cvd": exec_engine.cvd_snapshots(),
    }
