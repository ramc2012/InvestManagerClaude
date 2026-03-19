// FnO Multi-Day Research — TypeScript types

export type RRGQuadrant = 'Leading' | 'Improving' | 'Weakening' | 'Lagging';
export type FnODirection = 'bullish' | 'bearish' | 'neutral';
export type FnOLane = 'short_swing_30m' | 'swing_hourly';
export type PositionStatus = 'open' | 'closed_target' | 'closed_stop' | 'closed_time' | 'closed_reversal';

// ─── Sector ───────────────────────────────────────────────────────────────────

export interface FnOSectorStrength {
  sector: string;
  trade_date: string;
  rs_ratio: number;
  rs_momentum: number;
  rrg_quadrant: RRGQuadrant;
  regime_score: number;       // 0-20
  symbol_count: number;
  basket_return_1d: number;
  basket_return_5d: number;
  computed_at?: string;
}

// ─── Lane score ───────────────────────────────────────────────────────────────

export interface FnOLaneScore {
  score: number;             // 0-100
  actionable: boolean;       // score >= 70 and margin >= 10
  weights: {
    sector_regime: number;
    stock_rs: number;
    monthly_profile: number;
    weekly_profile: number;
    trend_expansion: number;
    vol_compression_release: number;
    liquidity: number;
  };
}

// ─── Factor scores ────────────────────────────────────────────────────────────

export interface FnOFactorScores {
  sector_regime_score: number;                   // 0-100
  stock_vs_sector_rs_score: number;              // 0-100
  monthly_profile_score: number;                 // 0-100
  weekly_profile_score: number;                  // 0-100
  trend_expansion_score: number;                 // 0-100
  volatility_compression_release_score: number;  // 0-100
  liquidity_score: number;                       // 0-100
}

// ─── Candidate ────────────────────────────────────────────────────────────────

export interface FnOCandidate {
  symbol: string;
  trade_date: string;
  sector: string;
  direction: FnODirection;

  // Composite
  composite_score: number;       // 0-100

  // Lane scores
  short_swing_score: number;     // 0-100
  swing_hourly_score: number;    // 0-100
  short_swing_actionable: boolean;
  swing_hourly_actionable: boolean;

  // Factor details
  factors?: FnOFactorScores;

  // Market data
  ltp: number;
  atr_pct: number;

  // Profile levels
  weekly_vah: number | null;
  weekly_val: number | null;
  weekly_poc: number | null;
  monthly_vah: number | null;
  monthly_val: number | null;
  monthly_poc: number | null;

  computed_at: string;
}

// ─── OI gate ──────────────────────────────────────────────────────────────────

export interface FnOOrderflowSummary {
  symbol: string;
  timeframe: '30m' | '60m';
  bars: {
    timestamp: string;
    close: number;
    bid_vol: number;
    ask_vol: number;
    delta: number;
    buying_pressure: number;
    imbalance_ratio: number;
  }[];
}

export interface FnOOptionGate {
  state: 'call_dominant' | 'put_dominant' | 'neutral' | 'rejected';
  reason: string;
  atm_strike: number;
  ce_oi_change: number;
  pe_oi_change: number;
  spread_pct: number;
  tradable: boolean;
}

// ─── Option ticket ────────────────────────────────────────────────────────────

export interface FnOTradeTicket {
  symbol: string;
  lane: FnOLane;
  direction: 'long' | 'short';
  option_type: 'CE' | 'PE';
  option_symbol: string;
  expiry: string;
  strike: number;
  entry_underlying_price: number;
  entry_option_price: number;
  stop_pct: number;
  target_pct: number;
  hard_exit_pct: number;
  max_sessions: number;
  rationale: string;
}

// ─── Paper position ───────────────────────────────────────────────────────────

export interface FnOPaperPosition {
  id: number;
  symbol: string;
  lane: FnOLane;
  direction: 'long' | 'short';
  entry_date: string;
  entry_bar_time: string;
  underlying_entry_price: number;
  underlying_exit_price: number | null;
  underlying_pnl_pct: number | null;
  option_symbol: string;
  option_entry_price: number;
  option_exit_price: number | null;
  option_pnl_pct: number | null;
  expiry: string;
  strike: number;
  option_type: 'CE' | 'PE';
  stop_pct: number;
  target_pct: number;
  hard_exit_pct: number;
  max_sessions: number;
  sessions_held: number;
  max_favorable_excursion: number;
  max_adverse_excursion: number;
  status: PositionStatus;
  exit_reason: string | null;
  exit_date: string | null;
  created_at: string;
  updated_at: string;
}

// ─── Overview ─────────────────────────────────────────────────────────────────

export interface BarClockState {
  timestamp_ist: string;
  is_market_hours: boolean;
  elapsed_minutes: number;
  bar_30m: {
    index: number;
    start: string;
    end: string;
    minutes_elapsed: number;
    minutes_remaining: number;
    pct_complete: number;
  };
  bar_60m: {
    index: number;
    start: string;
    end: string;
    minutes_elapsed: number;
    minutes_remaining: number;
    pct_complete: number;
  };
}

export interface FnOOverview {
  status: string;
  trade_date: string | null;
  universe_size: number;
  lanes: {
    short_swing_30m: { bullish_actionable: number; bearish_actionable: number };
    swing_hourly:    { bullish_actionable: number; bearish_actionable: number };
  };
  sectors: {
    leading:   string[];
    improving: string[];
    weakening: string[];
    lagging:   string[];
  };
  open_positions: number;
  bar_clock: BarClockState;
  last_refresh: string | null;
}

// ─── API response wrappers ────────────────────────────────────────────────────

export interface FnOCandidatesResponse {
  total: number;
  offset: number;
  limit: number;
  candidates: FnOCandidate[];
}

export interface FnOPositionsResponse {
  total: number;
  positions: FnOPaperPosition[];
}

export interface FnORefreshResponse {
  symbols_scored: number;
  sectors_computed: number;
  computed_at: string;
  short_swing_actionable: number;
  swing_hourly_actionable: number;
}

export interface FnOSymbolDetail {
  symbol: string;
  name: string;
  sector: string;
  lot_size: number;
  strike_interval: number;
  latest: FnOCandidate;
  history: FnOCandidate[];
  open_positions: FnOPaperPosition[];
  closed_positions: FnOPaperPosition[];
}

// ─── Filters ──────────────────────────────────────────────────────────────────

export interface FnOFilters {
  sector: string | null;
  direction: FnODirection | null;
  lane: FnOLane | null;
  actionable: boolean;
  minScore: number;
}

// ─── Historical Analytics ─────────────────────────────────────────────────────

export interface FnOIngestStatus {
  pipeline_running?: boolean;
  phase?: 'idle' | 'ingest' | 'compute' | 'done' | 'error';
  last_result?: Record<string, unknown> | null;
  // backward-compat fields
  ingest_running: boolean;
  compute_running: boolean;
  last_ingest_result?: { symbols_done?: number; symbols_failed?: number; total_bars?: number; error?: string } | null;
  last_compute_result?: { symbols_processed?: number; feature_rows?: number; outcome_rows?: number; error?: string } | null;
  compute_progress: { done: number; total: number; errors: number };
  symbols: { total: number; done: number; partial?: number; failed: number; pending: number; current?: string };
  total_ohlcv_bars: number;
  instruments_with_data?: number;
}

export interface ProbabilityRow {
  score_bucket: number;
  n: number;
  pct_3: number;
  pct_5: number;
  pct_10: number;
  pct_20: number;
  avg_ret_3d: number;
  avg_ret_5d: number;
  avg_mfe_5d: number;
  avg_mae_5d: number;
}

export interface ProbabilityTable {
  score_field: string;
  direction: string;
  rows: ProbabilityRow[];
  interpretation: string;
}

export interface FactorQuintile {
  quintile: number;
  n: number;
  val_min: number;
  val_max: number;
  val_avg: number;
  pct_hit: number;
  avg_ret_5d: number;
  avg_mfe_5d: number;
}

export interface HistoricalMove {
  symbol: string;
  trade_date: string;
  sector: string;
  close: number;
  composite_score: number;
  short_swing_score: number;
  swing_hourly_score: number;
  rsi_14: number;
  adx_14: number;
  atr_pct: number;
  roc_5: number;
  roc_20: number;
  bb_width: number;
  bb_position: number;
  vol_ratio: number;
  weekly_poc_pct: number;
  monthly_poc_pct: number;
  ret_1d: number;
  ret_3d: number;
  ret_5d: number;
  ret_10d: number;
  ret_15d: number;
  mfe_5d: number;
  mae_5d: number;
}

export interface CalibrationRow {
  factor: string;
  corr_ret5d: number;
  global_mean: number;
  mean_on_5pct_bull: number;
  mean_on_5pct_bear: number;
}

export interface HistoricalSeriesRow {
  trade_date: string;
  close: number;
  composite_score: number;
  short_swing_score: number;
  swing_hourly_score: number;
  rsi_14: number;
  adx_14: number;
  atr_pct: number;
  vol_ratio: number;
  bb_width: number;
  bb_position: number;
  ret_5d: number | null;
  mfe_5d: number | null;
  mae_5d: number | null;
  hit_5pct_bull: number | null;
  hit_5pct_bear: number | null;
}

// ─── Volatility Analytics ─────────────────────────────────────────────────────

/** One vol-adjusted mover row: symbol-day ranked by sigma efficiency */
export interface VolMover {
  symbol: string;
  trade_date: string;
  sector: string;
  hv_5: number;
  hv_20: number;
  hv_60: number;
  vol_regime: number;
  ret_5d: number;
  move_sigma_5d: number;
  composite_score: number;
  atr_pct: number;
}

/** Single scatter point: HV20 vs ret_5d, coloured by sigma */
export interface VolScatterPoint {
  symbol: string;
  trade_date: string;
  hv_20: number;
  ret_5d: number;
  move_sigma_5d: number;
  sector: string;
}

/** Vol-regime distribution bucket */
export interface VolRegimeBucket {
  bucket: string;       // e.g. '0.7-0.9'
  count: number;
  pct_of_universe: number;
  avg_ret_5d: number;   // avg forward return for signals in this bucket
  hit_rate_5pct: number; // % that hit +5% in 5d
}

// ─── US Market Types ─────────────────────────────────────────────────────────

export interface USPrediction {
  symbol: string;
  sector: string;
  close: number;
  composite_score: number;
  probability_5pct_5d: number;
  edge_over_baseline: number;
  confidence: 'high' | 'moderate' | 'low';
  assessment: string;      // e.g. 'STRONG_SETUP', 'MODERATE', 'WEAK'
  vol_regime: string;
  strategy: string;
  matching_setups: number;
  action: string;
}

export interface USSectorIndex {
  price: number;
  change: number;
  change_pct: number;
  volume: number;
  sector_name: string;
}

export interface USPipelineStatusResponse {
  pipeline_running: boolean;
  phase: string;
  ingest: { done: number; total: number; current?: string } | null;
  compute: { done: number; total: number } | null;
  last_result: Record<string, unknown> | null;
}

export interface USPredictResponse {
  status: string;
  market: string;
  total_symbols_analyzed: number;
  setups_found: number;
  setups: USPrediction[];
}
