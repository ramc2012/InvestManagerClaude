"""Ring-buffer p50/p99 latency tracker.

Zero external dependencies. Thread-safe for concurrent record() calls from
multiple async tasks or threads (uses a pre-allocated array + atomic index).

Usage:
    tracker = LatencyTracker("bar_to_signal", window=1000)
    t0 = time.monotonic_ns()
    ... do work ...
    tracker.record(t0)          # records elapsed since t0 in ns
    print(tracker.p99_ms())     # milliseconds
"""

from __future__ import annotations

import time
import threading
from typing import Any


class LatencyTracker:
    """Fixed-size ring buffer that tracks p50/p99 latency in nanoseconds.

    Parameters
    ----------
    name:   Logical name for this measurement (used in snapshot dict key).
    window: Ring buffer size.  Oldest samples are overwritten once full.
    """

    __slots__ = ("name", "_window", "_buf", "_idx", "_count", "_lock")

    def __init__(self, name: str, window: int = 1000) -> None:
        self.name = name
        self._window = window
        self._buf: list[int] = [0] * window
        self._idx = 0
        self._count = 0
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Hot path — called after every bar-close or order submit
    # ------------------------------------------------------------------

    def record(self, start_ns: int) -> None:
        """Record elapsed nanoseconds since *start_ns* = time.monotonic_ns()."""
        elapsed = time.monotonic_ns() - start_ns
        with self._lock:
            self._buf[self._idx] = elapsed
            self._idx = (self._idx + 1) % self._window
            if self._count < self._window:
                self._count += 1

    # ------------------------------------------------------------------
    # Percentile queries — called from status/telemetry endpoints (cold path)
    # ------------------------------------------------------------------

    def _sorted_sample(self) -> list[int]:
        with self._lock:
            data = self._buf[: self._count]
        return sorted(data)

    def p50_ms(self) -> float:
        """Return the p50 (median) latency in milliseconds."""
        s = self._sorted_sample()
        if not s:
            return 0.0
        mid = len(s) // 2
        return s[mid] / 1_000_000.0

    def p99_ms(self) -> float:
        """Return the p99 latency in milliseconds."""
        s = self._sorted_sample()
        if not s:
            return 0.0
        idx = max(0, int(len(s) * 0.99) - 1)
        return s[idx] / 1_000_000.0

    def p999_ms(self) -> float:
        """Return the p999 latency in milliseconds."""
        s = self._sorted_sample()
        if not s:
            return 0.0
        idx = max(0, int(len(s) * 0.999) - 1)
        return s[idx] / 1_000_000.0

    def min_ms(self) -> float:
        s = self._sorted_sample()
        return s[0] / 1_000_000.0 if s else 0.0

    def max_ms(self) -> float:
        s = self._sorted_sample()
        return s[-1] / 1_000_000.0 if s else 0.0

    def sample_count(self) -> int:
        with self._lock:
            return self._count

    def reset(self) -> None:
        with self._lock:
            self._buf = [0] * self._window
            self._idx = 0
            self._count = 0

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serialisable snapshot for the telemetry API."""
        return {
            "name": self.name,
            "samples": self.sample_count(),
            "p50_ms": round(self.p50_ms(), 3),
            "p99_ms": round(self.p99_ms(), 3),
            "p999_ms": round(self.p999_ms(), 3),
            "min_ms": round(self.min_ms(), 3),
            "max_ms": round(self.max_ms(), 3),
        }


# ---------------------------------------------------------------------------
# Global registry — modules import these singletons directly
# ---------------------------------------------------------------------------

# bar-close event → signal evaluation
BAR_TO_SIGNAL = LatencyTracker("bar_to_signal", window=2000)

# signal decision → order gateway submit() called
SIGNAL_TO_ORDER = LatencyTracker("signal_to_order", window=2000)

# full scan-loop cycle (legacy path, to baseline before removal)
SCAN_CYCLE = LatencyTracker("scan_cycle", window=500)

# order placed → broker HTTP response (REST path)
ORDER_REST = LatencyTracker("order_rest", window=500)


def all_snapshots() -> list[dict[str, Any]]:
    """Return snapshots for all global trackers."""
    return [t.snapshot() for t in (BAR_TO_SIGNAL, SIGNAL_TO_ORDER, SCAN_CYCLE, ORDER_REST)]
