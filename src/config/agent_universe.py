"""Shared watchlist and agent universe definitions."""

from __future__ import annotations

from typing import Iterable

from src.config.fno_constants import FNO_SYMBOLS as _FNO_SYMBOLS
from src.config.us_constants import US_SYMBOLS as _US_SYMBOLS, SECTOR_ETF_SYMBOLS as _SECTOR_ETF_SYMBOLS

NIFTY_SYMBOL = "NSE:NIFTY50-INDEX"
BANKNIFTY_SYMBOL = "NSE:NIFTYBANK-INDEX"
SENSEX_SYMBOL = "BSE:SENSEX-INDEX"
FINNIFTY_SYMBOL = "NSE:FINNIFTY-INDEX"
MIDCPNIFTY_SYMBOL = "NSE:NIFTYMIDCAP50-INDEX"

# Current Nifty 50 constituents (updated March 2026).
# Key changes applied vs original list:
#   - SHREECEM removed (exited Nifty 50 Dec 2023) → SHRIRAMFIN added
#   - BEL (Bharat Electronics) added (entered Nifty 50 2024)
NIFTY50_WATCHLIST_SYMBOLS: list[str] = [
    # Financials
    "NSE:HDFCBANK-EQ", "NSE:ICICIBANK-EQ", "NSE:KOTAKBANK-EQ",
    "NSE:AXISBANK-EQ", "NSE:SBIN-EQ", "NSE:INDUSINDBK-EQ",
    "NSE:BAJFINANCE-EQ", "NSE:BAJAJFINSV-EQ", "NSE:SHRIRAMFIN-EQ",
    "NSE:HDFCLIFE-EQ", "NSE:SBILIFE-EQ",
    # IT / Technology
    "NSE:TCS-EQ", "NSE:INFY-EQ", "NSE:HCLTECH-EQ", "NSE:WIPRO-EQ",
    "NSE:TECHM-EQ", "NSE:LTIM-EQ",
    # Energy / Oil & Gas
    "NSE:RELIANCE-EQ", "NSE:ONGC-EQ", "NSE:BPCL-EQ", "NSE:NTPC-EQ",
    "NSE:POWERGRID-EQ", "NSE:COALINDIA-EQ",
    # Consumer / FMCG
    "NSE:HINDUNILVR-EQ", "NSE:ITC-EQ", "NSE:NESTLEIND-EQ",
    "NSE:BRITANNIA-EQ", "NSE:TATACONSUM-EQ",
    # Auto
    "NSE:MARUTI-EQ", "NSE:BAJAJ-AUTO-EQ", "NSE:HEROMOTOCO-EQ",
    "NSE:EICHERMOT-EQ", "NSE:TATAMOTORS-EQ", "NSE:MM-EQ",
    # Industrials / Infra
    "NSE:LT-EQ", "NSE:ADANIPORTS-EQ", "NSE:BEL-EQ",
    # Metals / Materials
    "NSE:TATASTEEL-EQ", "NSE:JSWSTEEL-EQ", "NSE:HINDALCO-EQ",
    "NSE:GRASIM-EQ", "NSE:ULTRACEMCO-EQ",
    # Pharma / Healthcare
    "NSE:SUNPHARMA-EQ", "NSE:DRREDDY-EQ", "NSE:CIPLA-EQ",
    "NSE:DIVISLAB-EQ", "NSE:APOLLOHOSP-EQ",
    # Telecom / Media
    "NSE:BHARTIARTL-EQ",
    # Conglomerate / Other
    "NSE:ADANIENT-EQ", "NSE:ASIANPAINT-EQ", "NSE:TITAN-EQ",
]

# All 209 FnO equity symbols formatted as NSE:SYMBOL-EQ, plus indices.
_ALL_FNO_EQ = [f"NSE:{s}-EQ" for s in _FNO_SYMBOLS]

DEFAULT_AGENT_NSE_SYMBOLS: list[str] = [
    NIFTY_SYMBOL,
    BANKNIFTY_SYMBOL,
    FINNIFTY_SYMBOL,
    MIDCPNIFTY_SYMBOL,
    SENSEX_SYMBOL,
    *_ALL_FNO_EQ,
]

# All 192 US equities + 11 sector ETFs + benchmark ETFs, formatted as US:TICKER.
_ALL_US_TICKERS = [f"US:{s}" for s in _US_SYMBOLS] + [f"US:{s}" for s in _SECTOR_ETF_SYMBOLS]

DEFAULT_AGENT_US_SYMBOLS: list[str] = [
    "US:SPY",
    "US:QQQ",
    "US:DIA",
    "US:IWM",
    *_ALL_US_TICKERS,
]

DEFAULT_AGENT_CRYPTO_SYMBOLS: list[str] = [
    "CRYPTO:BTCUSDT",
    "CRYPTO:ETHUSDT",
    "CRYPTO:BNBUSDT",
    "CRYPTO:SOLUSDT",
    "CRYPTO:XRPUSDT",
    "CRYPTO:ADAUSDT",
    "CRYPTO:DOGEUSDT",
    "CRYPTO:AVAXUSDT",
    "CRYPTO:DOTUSDT",
    "CRYPTO:LINKUSDT",
]


def unique_symbols(values: Iterable[str]) -> list[str]:
    seen: set[str] = set()
    items: list[str] = []
    for raw in values:
        symbol = str(raw or "").strip()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        items.append(symbol)
    return items


def to_csv(values: Iterable[str]) -> str:
    return ",".join(unique_symbols(values))
