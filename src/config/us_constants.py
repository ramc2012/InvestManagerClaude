"""US equity constants for S&P 500 top stocks.

Contains ~200 top S&P 500 stocks organised by GICS sectors,
sector ETF benchmarks, and convenience look-up helpers.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class USInstrument:
    """Definition of a US-listed equity instrument."""

    symbol: str
    name: str
    sector: str
    exchange: Literal["NYSE", "NASDAQ"]


# ── Sector ETF Benchmarks ──────────────────────────────────────────────────
SECTOR_ETFS: dict[str, USInstrument] = {
    "XLK": USInstrument("XLK", "Technology Select Sector SPDR", "Technology", "NYSE"),
    "XLF": USInstrument("XLF", "Financial Select Sector SPDR", "Financials", "NYSE"),
    "XLV": USInstrument("XLV", "Health Care Select Sector SPDR", "Healthcare", "NYSE"),
    "XLE": USInstrument("XLE", "Energy Select Sector SPDR", "Energy", "NYSE"),
    "XLI": USInstrument("XLI", "Industrial Select Sector SPDR", "Industrials", "NYSE"),
    "XLC": USInstrument("XLC", "Communication Services Select Sector SPDR", "Communication Services", "NYSE"),
    "XLY": USInstrument("XLY", "Consumer Discretionary Select Sector SPDR", "Consumer Discretionary", "NYSE"),
    "XLP": USInstrument("XLP", "Consumer Staples Select Sector SPDR", "Consumer Staples", "NYSE"),
    "XLU": USInstrument("XLU", "Utilities Select Sector SPDR", "Utilities", "NYSE"),
    "XLRE": USInstrument("XLRE", "Real Estate Select Sector SPDR", "Real Estate", "NYSE"),
    "XLB": USInstrument("XLB", "Materials Select Sector SPDR", "Materials", "NYSE"),
}

# ── Overall Benchmark ──────────────────────────────────────────────────────
BENCHMARK: USInstrument = USInstrument("SPY", "SPDR S&P 500 ETF Trust", "Index", "NYSE")

# ── S&P 500 Top Equities (~200 stocks) ─────────────────────────────────────
# Sorted alphabetically within each sector.  Exchange assignments reflect
# the primary listing as of early 2026.

US_EQUITY: dict[str, USInstrument] = {
    # ── Technology (24) ─────────────────────────────────────────────────────
    "AAPL": USInstrument("AAPL", "Apple Inc", "Technology", "NASDAQ"),
    "ADBE": USInstrument("ADBE", "Adobe Inc", "Technology", "NASDAQ"),
    "AMAT": USInstrument("AMAT", "Applied Materials", "Technology", "NASDAQ"),
    "AMD": USInstrument("AMD", "Advanced Micro Devices", "Technology", "NASDAQ"),
    "AVGO": USInstrument("AVGO", "Broadcom Inc", "Technology", "NASDAQ"),
    "CDNS": USInstrument("CDNS", "Cadence Design Systems", "Technology", "NASDAQ"),
    "CRM": USInstrument("CRM", "Salesforce Inc", "Technology", "NYSE"),
    "CRWD": USInstrument("CRWD", "CrowdStrike Holdings", "Technology", "NASDAQ"),
    "CSCO": USInstrument("CSCO", "Cisco Systems", "Technology", "NASDAQ"),
    "FTNT": USInstrument("FTNT", "Fortinet Inc", "Technology", "NASDAQ"),
    "GOOGL": USInstrument("GOOGL", "Alphabet Inc Class A", "Technology", "NASDAQ"),
    "INTC": USInstrument("INTC", "Intel Corp", "Technology", "NASDAQ"),
    "KLAC": USInstrument("KLAC", "KLA Corp", "Technology", "NASDAQ"),
    "LRCX": USInstrument("LRCX", "Lam Research", "Technology", "NASDAQ"),
    "META": USInstrument("META", "Meta Platforms Inc", "Technology", "NASDAQ"),
    "MSFT": USInstrument("MSFT", "Microsoft Corp", "Technology", "NASDAQ"),
    "MU": USInstrument("MU", "Micron Technology", "Technology", "NASDAQ"),
    "NOW": USInstrument("NOW", "ServiceNow Inc", "Technology", "NYSE"),
    "NVDA": USInstrument("NVDA", "NVIDIA Corp", "Technology", "NASDAQ"),
    "ORCL": USInstrument("ORCL", "Oracle Corp", "Technology", "NYSE"),
    "PANW": USInstrument("PANW", "Palo Alto Networks", "Technology", "NASDAQ"),
    "QCOM": USInstrument("QCOM", "Qualcomm Inc", "Technology", "NASDAQ"),
    "SNPS": USInstrument("SNPS", "Synopsys Inc", "Technology", "NASDAQ"),
    "TXN": USInstrument("TXN", "Texas Instruments", "Technology", "NASDAQ"),

    # ── Healthcare (20) ────────────────────────────────────────────────────
    "ABT": USInstrument("ABT", "Abbott Laboratories", "Healthcare", "NYSE"),
    "ABBV": USInstrument("ABBV", "AbbVie Inc", "Healthcare", "NYSE"),
    "AMGN": USInstrument("AMGN", "Amgen Inc", "Healthcare", "NASDAQ"),
    "BMY": USInstrument("BMY", "Bristol-Myers Squibb", "Healthcare", "NYSE"),
    "BSX": USInstrument("BSX", "Boston Scientific", "Healthcare", "NYSE"),
    "DHR": USInstrument("DHR", "Danaher Corp", "Healthcare", "NYSE"),
    "ELV": USInstrument("ELV", "Elevance Health", "Healthcare", "NYSE"),
    "GILD": USInstrument("GILD", "Gilead Sciences", "Healthcare", "NASDAQ"),
    "ISRG": USInstrument("ISRG", "Intuitive Surgical", "Healthcare", "NASDAQ"),
    "JNJ": USInstrument("JNJ", "Johnson & Johnson", "Healthcare", "NYSE"),
    "LLY": USInstrument("LLY", "Eli Lilly & Co", "Healthcare", "NYSE"),
    "MDT": USInstrument("MDT", "Medtronic PLC", "Healthcare", "NYSE"),
    "MRK": USInstrument("MRK", "Merck & Co", "Healthcare", "NYSE"),
    "PFE": USInstrument("PFE", "Pfizer Inc", "Healthcare", "NYSE"),
    "REGN": USInstrument("REGN", "Regeneron Pharmaceuticals", "Healthcare", "NASDAQ"),
    "SYK": USInstrument("SYK", "Stryker Corp", "Healthcare", "NYSE"),
    "TMO": USInstrument("TMO", "Thermo Fisher Scientific", "Healthcare", "NYSE"),
    "UNH": USInstrument("UNH", "UnitedHealth Group", "Healthcare", "NYSE"),
    "VRTX": USInstrument("VRTX", "Vertex Pharmaceuticals", "Healthcare", "NASDAQ"),
    "ZTS": USInstrument("ZTS", "Zoetis Inc", "Healthcare", "NYSE"),

    # ── Financials (20) ────────────────────────────────────────────────────
    "AON": USInstrument("AON", "Aon PLC", "Financials", "NYSE"),
    "AXP": USInstrument("AXP", "American Express", "Financials", "NYSE"),
    "BAC": USInstrument("BAC", "Bank of America", "Financials", "NYSE"),
    "BLK": USInstrument("BLK", "BlackRock Inc", "Financials", "NYSE"),
    "C": USInstrument("C", "Citigroup Inc", "Financials", "NYSE"),
    "CME": USInstrument("CME", "CME Group", "Financials", "NASDAQ"),
    "GS": USInstrument("GS", "Goldman Sachs", "Financials", "NYSE"),
    "ICE": USInstrument("ICE", "Intercontinental Exchange", "Financials", "NYSE"),
    "JPM": USInstrument("JPM", "JPMorgan Chase", "Financials", "NYSE"),
    "MCO": USInstrument("MCO", "Moody's Corp", "Financials", "NYSE"),
    "MET": USInstrument("MET", "MetLife Inc", "Financials", "NYSE"),
    "MMC": USInstrument("MMC", "Marsh & McLennan", "Financials", "NYSE"),
    "MS": USInstrument("MS", "Morgan Stanley", "Financials", "NYSE"),
    "PNC": USInstrument("PNC", "PNC Financial Services", "Financials", "NYSE"),
    "PRU": USInstrument("PRU", "Prudential Financial", "Financials", "NYSE"),
    "SCHW": USInstrument("SCHW", "Charles Schwab", "Financials", "NYSE"),
    "SPGI": USInstrument("SPGI", "S&P Global Inc", "Financials", "NYSE"),
    "TFC": USInstrument("TFC", "Truist Financial", "Financials", "NYSE"),
    "USB": USInstrument("USB", "US Bancorp", "Financials", "NYSE"),
    "WFC": USInstrument("WFC", "Wells Fargo", "Financials", "NYSE"),

    # ── Consumer Discretionary (20) ────────────────────────────────────────
    "AMZN": USInstrument("AMZN", "Amazon.com Inc", "Consumer Discretionary", "NASDAQ"),
    "AZO": USInstrument("AZO", "AutoZone Inc", "Consumer Discretionary", "NYSE"),
    "BKNG": USInstrument("BKNG", "Booking Holdings", "Consumer Discretionary", "NASDAQ"),
    "CMG": USInstrument("CMG", "Chipotle Mexican Grill", "Consumer Discretionary", "NYSE"),
    "DHI": USInstrument("DHI", "D.R. Horton", "Consumer Discretionary", "NYSE"),
    "F": USInstrument("F", "Ford Motor Co", "Consumer Discretionary", "NYSE"),
    "GM": USInstrument("GM", "General Motors", "Consumer Discretionary", "NYSE"),
    "HD": USInstrument("HD", "Home Depot", "Consumer Discretionary", "NYSE"),
    "HLT": USInstrument("HLT", "Hilton Worldwide", "Consumer Discretionary", "NYSE"),
    "LEN": USInstrument("LEN", "Lennar Corp", "Consumer Discretionary", "NYSE"),
    "LOW": USInstrument("LOW", "Lowe's Companies", "Consumer Discretionary", "NYSE"),
    "MAR": USInstrument("MAR", "Marriott International", "Consumer Discretionary", "NASDAQ"),
    "MCD": USInstrument("MCD", "McDonald's Corp", "Consumer Discretionary", "NYSE"),
    "NKE": USInstrument("NKE", "Nike Inc", "Consumer Discretionary", "NYSE"),
    "ORLY": USInstrument("ORLY", "O'Reilly Automotive", "Consumer Discretionary", "NASDAQ"),
    "ROST": USInstrument("ROST", "Ross Stores", "Consumer Discretionary", "NASDAQ"),
    "SBUX": USInstrument("SBUX", "Starbucks Corp", "Consumer Discretionary", "NASDAQ"),
    "TJX": USInstrument("TJX", "TJX Companies", "Consumer Discretionary", "NYSE"),
    "TSLA": USInstrument("TSLA", "Tesla Inc", "Consumer Discretionary", "NASDAQ"),
    "YUM": USInstrument("YUM", "Yum! Brands", "Consumer Discretionary", "NYSE"),

    # ── Communication Services (10) ────────────────────────────────────────
    "CMCSA": USInstrument("CMCSA", "Comcast Corp", "Communication Services", "NASDAQ"),
    "DIS": USInstrument("DIS", "Walt Disney Co", "Communication Services", "NYSE"),
    "EA": USInstrument("EA", "Electronic Arts", "Communication Services", "NASDAQ"),
    "GOOG": USInstrument("GOOG", "Alphabet Inc Class C", "Communication Services", "NASDAQ"),
    "NFLX": USInstrument("NFLX", "Netflix Inc", "Communication Services", "NASDAQ"),
    "T": USInstrument("T", "AT&T Inc", "Communication Services", "NYSE"),
    "TMUS": USInstrument("TMUS", "T-Mobile US", "Communication Services", "NASDAQ"),
    "TTWO": USInstrument("TTWO", "Take-Two Interactive", "Communication Services", "NASDAQ"),
    "VZ": USInstrument("VZ", "Verizon Communications", "Communication Services", "NYSE"),
    "WBD": USInstrument("WBD", "Warner Bros Discovery", "Communication Services", "NASDAQ"),

    # ── Industrials (20) ───────────────────────────────────────────────────
    "BA": USInstrument("BA", "Boeing Co", "Industrials", "NYSE"),
    "CAT": USInstrument("CAT", "Caterpillar Inc", "Industrials", "NYSE"),
    "CSX": USInstrument("CSX", "CSX Corp", "Industrials", "NASDAQ"),
    "DE": USInstrument("DE", "Deere & Co", "Industrials", "NYSE"),
    "EMR": USInstrument("EMR", "Emerson Electric", "Industrials", "NYSE"),
    "ETN": USInstrument("ETN", "Eaton Corp", "Industrials", "NYSE"),
    "FAST": USInstrument("FAST", "Fastenal Co", "Industrials", "NASDAQ"),
    "FDX": USInstrument("FDX", "FedEx Corp", "Industrials", "NYSE"),
    "GD": USInstrument("GD", "General Dynamics", "Industrials", "NYSE"),
    "GE": USInstrument("GE", "GE Aerospace", "Industrials", "NYSE"),
    "HON": USInstrument("HON", "Honeywell International", "Industrials", "NASDAQ"),
    "ITW": USInstrument("ITW", "Illinois Tool Works", "Industrials", "NYSE"),
    "LMT": USInstrument("LMT", "Lockheed Martin", "Industrials", "NYSE"),
    "NOC": USInstrument("NOC", "Northrop Grumman", "Industrials", "NYSE"),
    "NSC": USInstrument("NSC", "Norfolk Southern", "Industrials", "NYSE"),
    "PCAR": USInstrument("PCAR", "PACCAR Inc", "Industrials", "NASDAQ"),
    "RTX": USInstrument("RTX", "RTX Corp", "Industrials", "NYSE"),
    "UNP": USInstrument("UNP", "Union Pacific", "Industrials", "NYSE"),
    "UPS": USInstrument("UPS", "United Parcel Service", "Industrials", "NYSE"),
    "WM": USInstrument("WM", "Waste Management", "Industrials", "NYSE"),

    # ── Consumer Staples (19) ──────────────────────────────────────────────
    "CHD": USInstrument("CHD", "Church & Dwight", "Consumer Staples", "NYSE"),
    "CL": USInstrument("CL", "Colgate-Palmolive", "Consumer Staples", "NYSE"),
    "CLX": USInstrument("CLX", "Clorox Co", "Consumer Staples", "NYSE"),
    "COST": USInstrument("COST", "Costco Wholesale", "Consumer Staples", "NASDAQ"),
    "EL": USInstrument("EL", "Estee Lauder", "Consumer Staples", "NYSE"),
    "GIS": USInstrument("GIS", "General Mills", "Consumer Staples", "NYSE"),
    "HSY": USInstrument("HSY", "Hershey Co", "Consumer Staples", "NYSE"),
    "K": USInstrument("K", "Kellanova", "Consumer Staples", "NYSE"),
    "KHC": USInstrument("KHC", "Kraft Heinz", "Consumer Staples", "NASDAQ"),
    "KMB": USInstrument("KMB", "Kimberly-Clark", "Consumer Staples", "NYSE"),
    "KO": USInstrument("KO", "Coca-Cola Co", "Consumer Staples", "NYSE"),
    "MNST": USInstrument("MNST", "Monster Beverage", "Consumer Staples", "NASDAQ"),
    "MO": USInstrument("MO", "Altria Group", "Consumer Staples", "NYSE"),
    "PEP": USInstrument("PEP", "PepsiCo Inc", "Consumer Staples", "NASDAQ"),
    "PG": USInstrument("PG", "Procter & Gamble", "Consumer Staples", "NYSE"),
    "PM": USInstrument("PM", "Philip Morris International", "Consumer Staples", "NYSE"),
    "STZ": USInstrument("STZ", "Constellation Brands", "Consumer Staples", "NYSE"),
    "SYY": USInstrument("SYY", "Sysco Corp", "Consumer Staples", "NYSE"),
    "WMT": USInstrument("WMT", "Walmart Inc", "Consumer Staples", "NYSE"),

    # ── Energy (15) ────────────────────────────────────────────────────────
    "BKR": USInstrument("BKR", "Baker Hughes", "Energy", "NASDAQ"),
    "COP": USInstrument("COP", "ConocoPhillips", "Energy", "NYSE"),
    "CVX": USInstrument("CVX", "Chevron Corp", "Energy", "NYSE"),
    "DVN": USInstrument("DVN", "Devon Energy", "Energy", "NYSE"),
    "EOG": USInstrument("EOG", "EOG Resources", "Energy", "NYSE"),
    "FANG": USInstrument("FANG", "Diamondback Energy", "Energy", "NASDAQ"),
    "HAL": USInstrument("HAL", "Halliburton Co", "Energy", "NYSE"),
    "HES": USInstrument("HES", "Hess Corp", "Energy", "NYSE"),
    "MPC": USInstrument("MPC", "Marathon Petroleum", "Energy", "NYSE"),
    "OXY": USInstrument("OXY", "Occidental Petroleum", "Energy", "NYSE"),
    "PSX": USInstrument("PSX", "Phillips 66", "Energy", "NYSE"),
    "PXD": USInstrument("PXD", "Pioneer Natural Resources", "Energy", "NYSE"),
    "SLB": USInstrument("SLB", "Schlumberger Ltd", "Energy", "NYSE"),
    "VLO": USInstrument("VLO", "Valero Energy", "Energy", "NYSE"),
    "XOM": USInstrument("XOM", "Exxon Mobil", "Energy", "NYSE"),

    # ── Utilities (15) ─────────────────────────────────────────────────────
    "AEE": USInstrument("AEE", "Ameren Corp", "Utilities", "NYSE"),
    "AEP": USInstrument("AEP", "American Electric Power", "Utilities", "NASDAQ"),
    "CMS": USInstrument("CMS", "CMS Energy", "Utilities", "NYSE"),
    "D": USInstrument("D", "Dominion Energy", "Utilities", "NYSE"),
    "DTE": USInstrument("DTE", "DTE Energy", "Utilities", "NYSE"),
    "DUK": USInstrument("DUK", "Duke Energy", "Utilities", "NYSE"),
    "ED": USInstrument("ED", "Consolidated Edison", "Utilities", "NYSE"),
    "ES": USInstrument("ES", "Eversource Energy", "Utilities", "NYSE"),
    "EXC": USInstrument("EXC", "Exelon Corp", "Utilities", "NASDAQ"),
    "NEE": USInstrument("NEE", "NextEra Energy", "Utilities", "NYSE"),
    "PPL": USInstrument("PPL", "PPL Corp", "Utilities", "NYSE"),
    "SO": USInstrument("SO", "Southern Co", "Utilities", "NYSE"),
    "SRE": USInstrument("SRE", "Sempra", "Utilities", "NYSE"),
    "WEC": USInstrument("WEC", "WEC Energy Group", "Utilities", "NYSE"),
    "XEL": USInstrument("XEL", "Xcel Energy", "Utilities", "NASDAQ"),

    # ── Real Estate (14) ───────────────────────────────────────────────────
    "AMT": USInstrument("AMT", "American Tower", "Real Estate", "NYSE"),
    "AVB": USInstrument("AVB", "AvalonBay Communities", "Real Estate", "NYSE"),
    "CCI": USInstrument("CCI", "Crown Castle Inc", "Real Estate", "NYSE"),
    "DLR": USInstrument("DLR", "Digital Realty Trust", "Real Estate", "NYSE"),
    "EQIX": USInstrument("EQIX", "Equinix Inc", "Real Estate", "NASDAQ"),
    "EQR": USInstrument("EQR", "Equity Residential", "Real Estate", "NYSE"),
    "ESS": USInstrument("ESS", "Essex Property Trust", "Real Estate", "NYSE"),
    "MAA": USInstrument("MAA", "Mid-America Apartment", "Real Estate", "NYSE"),
    "O": USInstrument("O", "Realty Income Corp", "Real Estate", "NYSE"),
    "PLD": USInstrument("PLD", "Prologis Inc", "Real Estate", "NYSE"),
    "PSA": USInstrument("PSA", "Public Storage", "Real Estate", "NYSE"),
    "SPG": USInstrument("SPG", "Simon Property Group", "Real Estate", "NYSE"),
    "UDR": USInstrument("UDR", "UDR Inc", "Real Estate", "NYSE"),
    "WELL": USInstrument("WELL", "Welltower Inc", "Real Estate", "NYSE"),

    # ── Materials (15) ─────────────────────────────────────────────────────
    "ALB": USInstrument("ALB", "Albemarle Corp", "Materials", "NYSE"),
    "APD": USInstrument("APD", "Air Products & Chemicals", "Materials", "NYSE"),
    "CE": USInstrument("CE", "Celanese Corp", "Materials", "NYSE"),
    "DD": USInstrument("DD", "DuPont de Nemours", "Materials", "NYSE"),
    "DOW": USInstrument("DOW", "Dow Inc", "Materials", "NYSE"),
    "ECL": USInstrument("ECL", "Ecolab Inc", "Materials", "NYSE"),
    "FCX": USInstrument("FCX", "Freeport-McMoRan", "Materials", "NYSE"),
    "IP": USInstrument("IP", "International Paper", "Materials", "NYSE"),
    "LIN": USInstrument("LIN", "Linde PLC", "Materials", "NASDAQ"),
    "MLM": USInstrument("MLM", "Martin Marietta Materials", "Materials", "NYSE"),
    "NEM": USInstrument("NEM", "Newmont Corp", "Materials", "NYSE"),
    "NUE": USInstrument("NUE", "Nucor Corp", "Materials", "NYSE"),
    "PPG": USInstrument("PPG", "PPG Industries", "Materials", "NYSE"),
    "SHW": USInstrument("SHW", "Sherwin-Williams", "Materials", "NYSE"),
    "VMC": USInstrument("VMC", "Vulcan Materials", "Materials", "NYSE"),
}

# ── Combined lookup (equities + ETFs + benchmark) ─────────────────────────
ALL_US: dict[str, USInstrument] = {
    **US_EQUITY,
    **SECTOR_ETFS,
    BENCHMARK.symbol: BENCHMARK,
}

# ── Convenience lists ──────────────────────────────────────────────────────
US_SYMBOLS: list[str] = sorted(US_EQUITY.keys())
SECTOR_ETF_SYMBOLS: list[str] = sorted(SECTOR_ETFS.keys())

# ── Sector groupings (auto-built from US_EQUITY) ──────────────────────────
US_SECTORS: dict[str, list[str]] = {}
for _sym, _inst in US_EQUITY.items():
    US_SECTORS.setdefault(_inst.sector, []).append(_sym)
for _sector in US_SECTORS:
    US_SECTORS[_sector].sort()


def get_us_instrument(symbol: str) -> USInstrument | None:
    """Look up a US instrument by ticker symbol.

    Searches equities, sector ETFs, and the SPY benchmark.

    Parameters
    ----------
    symbol:
        Ticker symbol (e.g. ``"AAPL"``, ``"XLK"``, ``"SPY"``).

    Returns
    -------
    USInstrument | None
        The matching instrument, or ``None`` if not found.
    """
    return ALL_US.get(symbol)


def get_sector_symbols(sector: str) -> list[str]:
    """Return all equity symbols belonging to a GICS sector.

    Parameters
    ----------
    sector:
        Sector name exactly as stored (e.g. ``"Technology"``,
        ``"Consumer Discretionary"``).

    Returns
    -------
    list[str]
        Sorted list of ticker symbols, or empty list if sector unknown.
    """
    return US_SECTORS.get(sector, [])


def get_sector_etf(sector: str) -> USInstrument | None:
    """Return the SPDR sector ETF for a given GICS sector name.

    Parameters
    ----------
    sector:
        Sector name (e.g. ``"Technology"``).

    Returns
    -------
    USInstrument | None
        The sector ETF instrument, or ``None`` if no mapping exists.
    """
    _SECTOR_TO_ETF: dict[str, str] = {
        "Technology": "XLK",
        "Financials": "XLF",
        "Healthcare": "XLV",
        "Energy": "XLE",
        "Industrials": "XLI",
        "Communication Services": "XLC",
        "Consumer Discretionary": "XLY",
        "Consumer Staples": "XLP",
        "Utilities": "XLU",
        "Real Estate": "XLRE",
        "Materials": "XLB",
    }
    etf_symbol = _SECTOR_TO_ETF.get(sector)
    return SECTOR_ETFS.get(etf_symbol) if etf_symbol else None
