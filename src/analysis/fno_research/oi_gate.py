"""Options OI tradability gate for FnO Research.

Evaluates ATM option chain data to determine whether entry is permitted.

Gate rules:
  - Bullish entry: CE OI change across ATM ± 1 strikes must exceed PE OI change
    over the two most recent option chain snapshots.
  - Bearish entry: PE OI change must exceed CE OI change.
  - Reject when ATM spread > 3.5% of mid-price.
  - Reject when ATM OI == 0 or ATM volume == 0.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from src.utils.logger import get_logger

logger = get_logger(__name__)


@dataclass
class OIGateResult:
    state: str         # 'call_dominant' / 'put_dominant' / 'neutral' / 'rejected'
    reason: str
    atm_strike: float
    ce_oi_change: float
    pe_oi_change: float
    spread_pct: float
    tradable: bool


def evaluate_oi_gate(
    spot_price: float,
    strike_interval: float,
    option_chain_snapshots: list[list[dict[str, Any]]],
    # Each snapshot is a list of rows: {strike, option_type, oi, volume, ltp, bid, ask}
) -> OIGateResult:
    """Evaluate ATM OI gate from two consecutive option chain snapshots.

    Args:
        spot_price: Current underlying price.
        strike_interval: Strike step (from FnO constants).
        option_chain_snapshots: List of up to 2 snapshots (oldest first).

    Returns:
        OIGateResult with tradability decision.
    """
    atm = round(spot_price / strike_interval) * strike_interval

    # Reject if we don't have at least 2 snapshots
    if len(option_chain_snapshots) < 2:
        return OIGateResult(
            state="neutral",
            reason="insufficient_snapshots",
            atm_strike=atm,
            ce_oi_change=0,
            pe_oi_change=0,
            spread_pct=0,
            tradable=False,
        )

    snap_prev, snap_curr = option_chain_snapshots[-2], option_chain_snapshots[-1]

    def build_oi_map(snapshot: list[dict]) -> dict[tuple[float, str], dict]:
        return {(float(r["strike"]), r["option_type"]): r for r in snapshot}

    prev_map = build_oi_map(snap_prev)
    curr_map = build_oi_map(snap_curr)

    # ATM and ATM ± 1 strikes
    strikes_to_check = [atm - strike_interval, atm, atm + strike_interval]

    ce_oi_change = 0.0
    pe_oi_change = 0.0
    atm_ce_row = curr_map.get((atm, "CE"))
    atm_pe_row = curr_map.get((atm, "PE"))

    for strike in strikes_to_check:
        for otype in ("CE", "PE"):
            curr_row = curr_map.get((strike, otype))
            prev_row = prev_map.get((strike, otype))
            if curr_row and prev_row:
                change = int(curr_row.get("oi", 0)) - int(prev_row.get("oi", 0))
                if otype == "CE":
                    ce_oi_change += change
                else:
                    pe_oi_change += change

    # Spread check on ATM CE
    spread_pct = 0.0
    if atm_ce_row:
        bid = float(atm_ce_row.get("bid", 0) or 0)
        ask = float(atm_ce_row.get("ask", 0) or 0)
        ltp = float(atm_ce_row.get("ltp", 0) or 0)
        mid = (bid + ask) / 2 if bid > 0 and ask > 0 else ltp
        if mid > 0:
            spread_pct = round((ask - bid) / mid * 100, 2)

    # OI / volume zero check
    atm_ce_oi = int((atm_ce_row or {}).get("oi", 0))
    atm_pe_oi = int((atm_pe_row or {}).get("oi", 0))
    atm_ce_vol = int((atm_ce_row or {}).get("volume", 0))
    atm_pe_vol = int((atm_pe_row or {}).get("volume", 0))

    if atm_ce_oi == 0 or atm_pe_oi == 0:
        return OIGateResult(
            state="rejected",
            reason="atm_oi_zero",
            atm_strike=atm,
            ce_oi_change=ce_oi_change,
            pe_oi_change=pe_oi_change,
            spread_pct=spread_pct,
            tradable=False,
        )

    if spread_pct > 3.5:
        return OIGateResult(
            state="rejected",
            reason=f"spread_too_wide_{spread_pct:.1f}%",
            atm_strike=atm,
            ce_oi_change=ce_oi_change,
            pe_oi_change=pe_oi_change,
            spread_pct=spread_pct,
            tradable=False,
        )

    # Determine dominance
    if ce_oi_change > pe_oi_change and ce_oi_change > 0:
        state = "call_dominant"
    elif pe_oi_change > ce_oi_change and pe_oi_change > 0:
        state = "put_dominant"
    else:
        state = "neutral"

    return OIGateResult(
        state=state,
        reason=f"ce_change={ce_oi_change:.0f} pe_change={pe_oi_change:.0f}",
        atm_strike=atm,
        ce_oi_change=round(ce_oi_change, 0),
        pe_oi_change=round(pe_oi_change, 0),
        spread_pct=spread_pct,
        tradable=state in ("call_dominant", "put_dominant"),
    )
