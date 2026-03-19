import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api';

// ─── Positional Status (matches API response from /agent/positional/status) ──

export interface PositionalMarketStats {
  open: number;
  closed: number;
  pnl: number;
  win_rate: number;
}

export interface PositionalPosition {
  symbol: string;
  entry_price: number;
  entry_date: string;
  market: string;
  target_pct: number;
  stop_pct: number;
  probability: number;
  composite_score: number;
  setups: string[];
  strategy_name: string;
  strength: string;
}

export interface PositionalStatus {
  enabled: boolean;
  capital: number;
  open_positions: PositionalPosition[];
  open_count: number;
  closed_trades: any[];
  total_closed: number;
  total_pnl: number;
  win_rate: number;
  avg_holding_days: number;
  nse_stats: PositionalMarketStats;
  us_stats: PositionalMarketStats;
  last_scan: string | null;
}

export function usePositionalStatus() {
  return useQuery<PositionalStatus>({
    queryKey: ['positional', 'status'],
    queryFn: () => apiFetch('/agent/positional/status'),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });
}

// ─── Open Positions ─────────────────────────────────────────────────────────

export function usePositionalOpenPositions() {
  return useQuery<PositionalPosition[]>({
    queryKey: ['positional', 'positions'],
    queryFn: () => apiFetch('/agent/positional/positions'),
    staleTime: 15_000,
    refetchInterval: 30_000,
  });
}

// ─── Closed Trades ──────────────────────────────────────────────────────────

export interface PositionalClosedTrade {
  symbol: string;
  market: string;
  entry_price: number;
  exit_price: number;
  entry_date: string;
  exit_date: string;
  pnl: number;
  pnl_pct: number;
  days_held: number;
  exit_reason: string;
  probability: number;
  setups: string[];
}

export function usePositionalClosedTrades(market?: string, limit = 50) {
  const params = new URLSearchParams();
  if (market && market !== 'all') params.set('market', market);
  params.set('limit', String(limit));

  return useQuery<PositionalClosedTrade[]>({
    queryKey: ['positional', 'closed', market, limit],
    queryFn: () => apiFetch(`/agent/positional/trades?${params.toString()}`),
    staleTime: 30_000,
  });
}

// ─── Cross-Market Insights (matches /research/fno/cross-market/insights) ────

export interface CrossMarketInsight {
  id: string;
  title: string;
  description: string;
  action: string;
  confidence: number;
}

export interface VolRegimeCalibration {
  regime: string;
  nse_hit_rate: number;
  us_hit_rate: number;
  universal_hit_rate: number;
  option_strategy: string;
  confidence: string;
}

export interface ScoreCalibrationRow {
  range: number[];
  nse_hit_rate: number;
  us_hit_rate: number;
  universal_hit_rate: number;
  edge_rating: string;
}

export interface FactorRank {
  factor: string;
  avg_corr: number;
  description: string;
}

export interface MarketBaseline {
  market: string;
  total_symbol_days: number;
  bull_5pct_rate: number;
  bull_10pct_rate: number;
  avg_5d_return: number;
  avg_mfe_5d: number;
  avg_mae_5d: number;
}

export interface CrossMarketData {
  insights: CrossMarketInsight[];
  baselines: Record<string, MarketBaseline>;
  vol_regime_calibration: VolRegimeCalibration[];
  score_calibration: ScoreCalibrationRow[];
  factor_rank: FactorRank[];
}

export function useCrossMarketInsights() {
  return useQuery<CrossMarketData>({
    queryKey: ['positional', 'cross-market'],
    queryFn: () => apiFetch('/research/fno/cross-market/insights'),
    staleTime: 300_000,
  });
}

// ─── Trigger Scan ───────────────────────────────────────────────────────────

export function usePositionalScan() {
  const qc = useQueryClient();
  return useMutation<PositionalStatus>({
    mutationFn: () => apiFetch('/agent/positional/scan', { method: 'POST' }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['positional'] });
    },
  });
}
