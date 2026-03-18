"""Option ticket generator for FnO Research paper trades.

Rules:
  - Bullish signal → buy ATM CE
  - Bearish signal → buy ATM PE
  - Expiry: use current monthly expiry if signal is > 3 calendar days before it;
    otherwise use next monthly expiry.
  - Long premium only — no naked shorts.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from src.config.expiry_utils import (
    build_option_symbol,
    get_atm_strike,
    get_upcoming_expiries,
)
from src.config.fno_constants import get_strike_interval
from src.utils.logger import get_logger

logger = get_logger(__name__)

# Lane management parameters
LANE_PARAMS: dict[str, dict[str, float | int]] = {
    "short_swing_30m": {
        "stop_pct":       -1.75,
        "target_pct":      3.0,
        "hard_exit_pct":   5.0,
        "max_sessions":    3,
    },
    "swing_hourly": {
        "stop_pct":       -4.0,
        "target_pct":     10.0,
        "hard_exit_pct":  20.0,
        "max_sessions":   15,
    },
}


@dataclass
class OptionTicket:
    symbol: str                  # underlying
    lane: str                    # short_swing_30m / swing_hourly
    direction: str               # long / short (underlying direction)
    option_type: str             # CE / PE
    option_symbol: str           # Fyers full symbol
    expiry: date
    strike: float
    entry_underlying_price: float
    entry_option_price: float    # mid-price at time of generation
    stop_pct: float
    target_pct: float
    hard_exit_pct: float
    max_sessions: int
    rationale: str


def generate_ticket(
    symbol: str,
    lane: str,
    direction: str,           # 'long' or 'short'
    spot_price: float,
    atm_option_row: dict[str, Any] | None,
    signal_date: date | None = None,
    exchange: str = "NSE",
) -> OptionTicket | None:
    """Generate an ATM option ticket for a paper trade.

    Args:
        symbol: FnO equity symbol (e.g. 'RELIANCE').
        lane: 'short_swing_30m' or 'swing_hourly'.
        direction: 'long' (buy CE) or 'short' (buy PE).
        spot_price: Current underlying price.
        atm_option_row: Latest ATM option chain row (bid, ask, ltp, expiry, strike).
        signal_date: Date of signal (defaults to today).
        exchange: Exchange prefix.

    Returns:
        OptionTicket or None if data is insufficient.
    """
    if signal_date is None:
        from datetime import datetime
        from src.config.market_hours import IST
        signal_date = datetime.now(tz=IST).date()

    strike_interval = get_strike_interval(symbol)
    atm_strike = get_atm_strike(spot_price, strike_interval)
    option_type = "CE" if direction == "long" else "PE"

    # Select expiry: > 3 calendar days to current monthly → use current month
    expiries = get_upcoming_expiries(symbol, count=3, from_date=signal_date)
    if not expiries:
        logger.warning("ticket_no_expiry", symbol=symbol)
        return None

    expiry = expiries[0]
    cal_days_to_expiry = (expiry - signal_date).days
    if cal_days_to_expiry <= 3 and len(expiries) > 1:
        expiry = expiries[1]

    option_sym = build_option_symbol(symbol, expiry, atm_strike, option_type, exchange)

    # Entry option price: mid-price if bid/ask available, else ltp
    entry_price = 0.0
    if atm_option_row:
        bid = float(atm_option_row.get("bid", 0) or 0)
        ask = float(atm_option_row.get("ask", 0) or 0)
        ltp = float(atm_option_row.get("ltp", 0) or 0)
        if bid > 0 and ask > 0:
            entry_price = round((bid + ask) / 2, 2)
        elif ltp > 0:
            entry_price = ltp

    params = LANE_PARAMS.get(lane, LANE_PARAMS["short_swing_30m"])

    rationale = (
        f"{direction.upper()} {option_type} on {symbol} via {lane}. "
        f"ATM={atm_strike}, expiry={expiry.isoformat()}, "
        f"stop={params['stop_pct']}% underlying, target={params['target_pct']}%"
    )

    return OptionTicket(
        symbol=symbol,
        lane=lane,
        direction=direction,
        option_type=option_type,
        option_symbol=option_sym,
        expiry=expiry,
        strike=atm_strike,
        entry_underlying_price=round(spot_price, 2),
        entry_option_price=entry_price,
        stop_pct=float(params["stop_pct"]),
        target_pct=float(params["target_pct"]),
        hard_exit_pct=float(params["hard_exit_pct"]),
        max_sessions=int(params["max_sessions"]),
        rationale=rationale,
    )
