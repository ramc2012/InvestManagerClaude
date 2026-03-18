"""FnO Multi-Day Research module.

Two-lane quantitative engine for the full 209-stock NSE FnO universe:
  - short_swing_30m : 3-5% underlying moves in 1-3 trading days (30m bar management)
  - swing_hourly    : 10-20% underlying moves in 10-15 trading days (60m bar management)

Entry and management decisions are bar-close based only — no intraday scalp logic.
"""
