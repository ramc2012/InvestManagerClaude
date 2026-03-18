"""Lane entry logic for FnO Research.

Evaluates entry conditions on completed bars only (never mid-bar).

short_swing_30m long trigger:
  - bullish daily rank (composite >= 55, direction == 'bullish')
  - sector in Leading or Improving
  - 30m close above prior session value area high OR prior session high
  - positive 30m delta trend (bid_volume < ask_volume on last 2 bars)
  - call-side ATM OI change > put-side ATM OI change

short_swing_30m short trigger: exact mirror (bearish conditions, put-side support)

swing_hourly long trigger:
  - bullish daily rank
  - sector allowed
  - hourly close above weekly VAH AND above monthly POC
  - positive hourly delta trend (last 2 completed hourly bars)
  - call-side ATM OI change > put-side ATM OI change

swing_hourly short trigger: exact mirror
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.analysis.fno_research.sector_engine import LONG_ALLOWED_QUADRANTS, SHORT_ALLOWED_QUADRANTS
from src.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class LaneEntryResult:
    """Result of a lane entry check."""
    triggered: bool
    direction: str          # long / short / none
    lane: str               # short_swing_30m / swing_hourly
    reason: str             # human-readable trigger description
    entry_bar_close: float  # underlying close price at trigger bar


def check_short_swing_entry(
    symbol: str,
    sector_quadrant: str,
    daily_direction: str,
    daily_composite: float,
    prior_session_vah: float | None,
    prior_session_high: float | None,
    prior_session_val: float | None,
    prior_session_low: float | None,
    last_two_30m_bars: list[dict[str, Any]],  # [{close, delta, bid_vol, ask_vol}]
    atm_oi_state: str,    # 'call_dominant' / 'put_dominant' / 'neutral'
) -> LaneEntryResult:
    """Evaluate short_swing_30m entry on the latest completed 30m bar.

    Args:
        last_two_30m_bars: List of the two most recent completed 30m bars,
            each with keys: close, delta, bid_vol, ask_vol. Ordered oldest first.
        atm_oi_state: Derived from OI gate — 'call_dominant' means CE OI change
            exceeded PE OI change over last 2 snapshots.
    """
    null = LaneEntryResult(
        triggered=False,
        direction="none",
        lane="short_swing_30m",
        reason="",
        entry_bar_close=0.0,
    )

    if not last_two_30m_bars or daily_composite < 50:
        return null

    bar = last_two_30m_bars[-1]
    close = float(bar.get("close", 0))

    # ── Long side ─────────────────────────────────────────────────────────────
    if (
        daily_direction == "bullish"
        and sector_quadrant in LONG_ALLOWED_QUADRANTS
        and daily_composite >= 55
    ):
        # Price trigger: above prior VAH or prior session high
        level_ok = False
        level_desc = ""
        if prior_session_vah and close > prior_session_vah:
            level_ok = True
            level_desc = f"above prior VAH {prior_session_vah:.1f}"
        elif prior_session_high and close > prior_session_high:
            level_ok = True
            level_desc = f"above prior high {prior_session_high:.1f}"

        # Orderflow: positive 30m delta trend
        delta_ok = False
        if len(last_two_30m_bars) >= 2:
            ask1 = float(last_two_30m_bars[-2].get("ask_vol", 1))
            bid1 = float(last_two_30m_bars[-2].get("bid_vol", 0))
            ask2 = float(last_two_30m_bars[-1].get("ask_vol", 1))
            bid2 = float(last_two_30m_bars[-1].get("bid_vol", 0))
            delta_ok = (ask1 > bid1) and (ask2 > bid2)
        else:
            # Fallback: use delta field if available
            delta = float(bar.get("delta", 0))
            delta_ok = delta > 0

        oi_ok = atm_oi_state == "call_dominant"

        if level_ok and delta_ok and oi_ok:
            return LaneEntryResult(
                triggered=True,
                direction="long",
                lane="short_swing_30m",
                reason=f"30m long: {level_desc}, delta positive, CE OI dominant",
                entry_bar_close=close,
            )

    # ── Short side ────────────────────────────────────────────────────────────
    if (
        daily_direction == "bearish"
        and sector_quadrant in SHORT_ALLOWED_QUADRANTS
        and daily_composite >= 55
    ):
        level_ok = False
        level_desc = ""
        if prior_session_val and close < prior_session_val:
            level_ok = True
            level_desc = f"below prior VAL {prior_session_val:.1f}"
        elif prior_session_low and close < prior_session_low:
            level_ok = True
            level_desc = f"below prior low {prior_session_low:.1f}"

        delta_ok = False
        if len(last_two_30m_bars) >= 2:
            ask1 = float(last_two_30m_bars[-2].get("ask_vol", 0))
            bid1 = float(last_two_30m_bars[-2].get("bid_vol", 1))
            ask2 = float(last_two_30m_bars[-1].get("ask_vol", 0))
            bid2 = float(last_two_30m_bars[-1].get("bid_vol", 1))
            delta_ok = (bid1 > ask1) and (bid2 > ask2)
        else:
            delta = float(bar.get("delta", 0))
            delta_ok = delta < 0

        oi_ok = atm_oi_state == "put_dominant"

        if level_ok and delta_ok and oi_ok:
            return LaneEntryResult(
                triggered=True,
                direction="short",
                lane="short_swing_30m",
                reason=f"30m short: {level_desc}, delta negative, PE OI dominant",
                entry_bar_close=close,
            )

    return null


def check_swing_hourly_entry(
    symbol: str,
    sector_quadrant: str,
    daily_direction: str,
    daily_composite: float,
    weekly_vah: float | None,
    weekly_val: float | None,
    monthly_poc: float | None,
    last_two_60m_bars: list[dict[str, Any]],  # [{close, delta, bid_vol, ask_vol}]
    atm_oi_state: str,
) -> LaneEntryResult:
    """Evaluate swing_hourly entry on the latest completed 60m bar."""
    null = LaneEntryResult(
        triggered=False,
        direction="none",
        lane="swing_hourly",
        reason="",
        entry_bar_close=0.0,
    )

    if not last_two_60m_bars or daily_composite < 50:
        return null

    bar = last_two_60m_bars[-1]
    close = float(bar.get("close", 0))

    # ── Long side ─────────────────────────────────────────────────────────────
    if (
        daily_direction == "bullish"
        and sector_quadrant in LONG_ALLOWED_QUADRANTS
        and daily_composite >= 55
    ):
        price_ok = (
            (weekly_vah is not None and close > weekly_vah)
            and (monthly_poc is not None and close > monthly_poc)
        )

        delta_ok = False
        if len(last_two_60m_bars) >= 2:
            ask1 = float(last_two_60m_bars[-2].get("ask_vol", 1))
            bid1 = float(last_two_60m_bars[-2].get("bid_vol", 0))
            ask2 = float(last_two_60m_bars[-1].get("ask_vol", 1))
            bid2 = float(last_two_60m_bars[-1].get("bid_vol", 0))
            delta_ok = (ask1 > bid1) and (ask2 > bid2)

        oi_ok = atm_oi_state == "call_dominant"

        if price_ok and delta_ok and oi_ok:
            return LaneEntryResult(
                triggered=True,
                direction="long",
                lane="swing_hourly",
                reason=(
                    f"60m long: above weekly VAH {weekly_vah:.1f} and "
                    f"monthly POC {monthly_poc:.1f}, delta positive, CE OI dominant"
                ),
                entry_bar_close=close,
            )

    # ── Short side ────────────────────────────────────────────────────────────
    if (
        daily_direction == "bearish"
        and sector_quadrant in SHORT_ALLOWED_QUADRANTS
        and daily_composite >= 55
    ):
        price_ok = (
            (weekly_val is not None and close < weekly_val)
            and (monthly_poc is not None and close < monthly_poc)
        )

        delta_ok = False
        if len(last_two_60m_bars) >= 2:
            ask1 = float(last_two_60m_bars[-2].get("ask_vol", 0))
            bid1 = float(last_two_60m_bars[-2].get("bid_vol", 1))
            ask2 = float(last_two_60m_bars[-1].get("ask_vol", 0))
            bid2 = float(last_two_60m_bars[-1].get("bid_vol", 1))
            delta_ok = (bid1 > ask1) and (bid2 > ask2)

        oi_ok = atm_oi_state == "put_dominant"

        if price_ok and delta_ok and oi_ok:
            return LaneEntryResult(
                triggered=True,
                direction="short",
                lane="swing_hourly",
                reason=(
                    f"60m short: below weekly VAL {weekly_val:.1f} and "
                    f"monthly POC {monthly_poc:.1f}, delta negative, PE OI dominant"
                ),
                entry_bar_close=close,
            )

    return null


# ── Management rules on completed bars ───────────────────────────────────────

def evaluate_position_management(
    lane: str,
    direction: str,
    entry_price: float,
    current_bar_close: float,
    sessions_held: int,
    max_favorable_excursion: float,
) -> tuple[bool, str]:
    """Decide whether to exit an open paper position at bar close.

    Returns:
        (should_exit, reason)
    """
    pnl_pct = (
        (current_bar_close - entry_price) / entry_price * 100
        if direction == "long"
        else (entry_price - current_bar_close) / entry_price * 100
    )

    if lane == "short_swing_30m":
        stop_pct = -1.75
        target_pct = 3.0
        hard_exit_pct = 5.0
        max_sessions = 3

        if pnl_pct <= stop_pct:
            return True, f"stop_loss {pnl_pct:.2f}%"
        if pnl_pct >= hard_exit_pct:
            return True, f"hard_exit {pnl_pct:.2f}%"
        # After +3% move, exit on first adverse bar
        if max_favorable_excursion >= target_pct and pnl_pct < max_favorable_excursion - 0.5:
            return True, f"reversal_after_target mfe={max_favorable_excursion:.2f}%"
        if sessions_held >= max_sessions:
            return True, f"time_exit {sessions_held} sessions"

    elif lane == "swing_hourly":
        stop_pct = -4.0
        target_pct = 10.0
        hard_exit_pct = 20.0
        max_sessions = 15

        if pnl_pct <= stop_pct:
            return True, f"stop_loss {pnl_pct:.2f}%"
        if pnl_pct >= hard_exit_pct:
            return True, f"hard_exit {pnl_pct:.2f}%"
        if max_favorable_excursion >= target_pct and pnl_pct < max_favorable_excursion - 1.5:
            return True, f"reversal_after_target mfe={max_favorable_excursion:.2f}%"
        if sessions_held >= max_sessions:
            return True, f"time_exit {sessions_held} sessions"

    return False, ""
