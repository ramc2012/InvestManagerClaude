import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { apiFetch } from '@/lib/api';
import type {
  FnOCandidatesResponse,
  FnOFilters,
  FnOIngestStatus,
  FnOLane,
  FnOOverview,
  FnOPositionsResponse,
  FnORefreshResponse,
  FnOSectorStrength,
  FnOSymbolDetail,
  ProbabilityTable,
  FactorQuintile,
  HistoricalMove,
  CalibrationRow,
  HistoricalSeriesRow,
  VolMover,
  VolScatterPoint,
  VolRegimeBucket,
  USPredictResponse,
  USPipelineStatusResponse,
} from '@/types/fno-research';

const BASE = '/research/fno';

// ─── Overview ─────────────────────────────────────────────────────────────────

export function useFnOOverview() {
  return useQuery<FnOOverview>({
    queryKey: ['fno', 'overview'],
    queryFn: () => apiFetch(`${BASE}/overview`),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });
}

// ─── Sectors ──────────────────────────────────────────────────────────────────

export function useFnOSectors() {
  return useQuery<FnOSectorStrength[]>({
    queryKey: ['fno', 'sectors'],
    queryFn: () => apiFetch(`${BASE}/sectors`),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

// ─── Candidates ───────────────────────────────────────────────────────────────

export function useFnOCandidates(filters: Partial<FnOFilters> & { limit?: number; offset?: number }) {
  const params = new URLSearchParams();
  if (filters.sector)     params.set('sector',    filters.sector);
  if (filters.direction)  params.set('direction', filters.direction);
  if (filters.lane)       params.set('lane',      filters.lane);
  if (filters.actionable) params.set('actionable','true');
  if (filters.minScore)   params.set('min_score', String(filters.minScore));
  if (filters.limit)      params.set('limit',     String(filters.limit));
  if (filters.offset)     params.set('offset',    String(filters.offset ?? 0));
  const qs = params.toString();

  return useQuery<FnOCandidatesResponse>({
    queryKey: ['fno', 'candidates', qs],
    queryFn: () => apiFetch(`${BASE}/candidates${qs ? `?${qs}` : ''}`),
    staleTime: 30_000,
  });
}

// ─── Symbol detail ────────────────────────────────────────────────────────────

export function useFnOSymbol(symbol: string | null) {
  return useQuery<FnOSymbolDetail>({
    queryKey: ['fno', 'symbol', symbol],
    queryFn: () => apiFetch(`${BASE}/symbol/${symbol}`),
    enabled: !!symbol,
    staleTime: 30_000,
  });
}

// ─── Positions ────────────────────────────────────────────────────────────────

export function useFnOPositions(status = 'open', lane?: FnOLane) {
  const params = new URLSearchParams({ status });
  if (lane) params.set('lane', lane);
  return useQuery<FnOPositionsResponse>({
    queryKey: ['fno', 'positions', status, lane],
    queryFn: () => apiFetch(`${BASE}/positions?${params.toString()}`),
    refetchInterval: 30_000,
    staleTime: 15_000,
  });
}

// ─── Refresh (mutation) ───────────────────────────────────────────────────────

export function useFnORefresh() {
  const qc = useQueryClient();
  return useMutation<FnORefreshResponse>({
    mutationFn: () => apiFetch(`${BASE}/refresh`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['fno'] }),
  });
}

// ─── Historical: ingest status ────────────────────────────────────────────────

export function useFnOIngestStatus() {
  return useQuery<FnOIngestStatus>({
    queryKey: ['fno', 'historical', 'status'],
    queryFn: () => apiFetch(`${BASE}/historical/status`),
    refetchInterval: (query) => {
      // Poll faster while pipeline is actively running
      const data = query.state.data as FnOIngestStatus | undefined;
      return data?.pipeline_running ? 4_000 : 15_000;
    },
    staleTime: 3_000,
  });
}

// ─── Historical: probability table ───────────────────────────────────────────

export function useFnOProbabilityTable(scoreField = 'composite_score', direction = 'bull') {
  return useQuery<ProbabilityTable>({
    queryKey: ['fno', 'historical', 'probability', scoreField, direction],
    queryFn: () =>
      apiFetch(`${BASE}/historical/probability?score_field=${scoreField}&direction=${direction}`),
    staleTime: 60_000,
  });
}

// ─── Historical: factor quintile analysis ────────────────────────────────────

export function useFnOFactorAnalysis(factor: string, direction = 'bull', symbol?: string) {
  const params = new URLSearchParams({ factor, direction });
  if (symbol) params.set('symbol', symbol);
  return useQuery<{ factor: string; direction: string; quintiles: FactorQuintile[] }>({
    queryKey: ['fno', 'historical', 'factor', factor, direction, symbol],
    queryFn: () => apiFetch(`${BASE}/historical/factor?${params.toString()}`),
    staleTime: 60_000,
  });
}

// ─── Historical: big moves list ───────────────────────────────────────────────

export function useFnOHistoricalMoves(
  opts: { symbol?: string; minRet?: number; direction?: string; limit?: number } = {},
) {
  const params = new URLSearchParams();
  if (opts.symbol)    params.set('symbol',    opts.symbol);
  if (opts.minRet)    params.set('min_ret',   String(opts.minRet));
  if (opts.direction) params.set('direction', opts.direction);
  if (opts.limit)     params.set('limit',     String(opts.limit));
  return useQuery<{ total: number; moves: HistoricalMove[] }>({
    queryKey: ['fno', 'historical', 'moves', params.toString()],
    queryFn: () => apiFetch(`${BASE}/historical/moves?${params.toString()}`),
    staleTime: 60_000,
  });
}

// ─── Historical: calibration ──────────────────────────────────────────────────

export function useFnOCalibration() {
  return useQuery<{ rows: CalibrationRow[] }>({
    queryKey: ['fno', 'historical', 'calibration'],
    queryFn: () => apiFetch(`${BASE}/historical/calibration`),
    staleTime: 300_000,
  });
}

// ─── Historical: full series for one symbol ───────────────────────────────────

export function useFnOHistoricalSeries(symbol: string | null, fromDate = '2020-01-01') {
  return useQuery<{ symbol: string; series: HistoricalSeriesRow[] }>({
    queryKey: ['fno', 'historical', 'series', symbol, fromDate],
    queryFn: () => apiFetch(`${BASE}/historical/symbol/${symbol}?from_date=${fromDate}`),
    enabled: !!symbol,
    staleTime: 120_000,
  });
}

// ─── Historical: unified pipeline (ingest + compute) ──────────────────────────

export function useFnOPipeline() {
  const qc = useQueryClient();
  return useMutation<{ status: string; message: string }, Error, { force?: boolean }>({
    mutationFn: ({ force = false }) =>
      apiFetch(`${BASE}/historical/run?force=${force}`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['fno', 'historical'] }),
  });
}

// ─── Historical: legacy separate triggers ─────────────────────────────────────

export function useFnOHistoricalIngest() {
  const qc = useQueryClient();
  return useMutation<{ status: string; message: string }, Error, { force?: boolean }>({
    mutationFn: ({ force = false }) =>
      apiFetch(`${BASE}/historical/ingest?force=${force}`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['fno', 'historical'] }),
  });
}

export function useFnOHistoricalCompute() {
  const qc = useQueryClient();
  return useMutation<{ status: string; message: string }, Error, { fromDate?: string }>({
    mutationFn: ({ fromDate = '2015-01-01' }) =>
      apiFetch(`${BASE}/historical/compute?from_date=${fromDate}`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['fno', 'historical'] }),
  });
}

// ─── Historical: vol-adjusted movers ─────────────────────────────────────────

export function useFnOVolMovers(
  opts: { direction?: string; minSigma?: number; limit?: number; fromDate?: string } = {},
) {
  const params = new URLSearchParams();
  params.set('direction', opts.direction ?? 'bull');
  if (opts.minSigma)  params.set('min_sigma', String(opts.minSigma));
  if (opts.limit)     params.set('limit',     String(opts.limit));
  if (opts.fromDate)  params.set('from_date', opts.fromDate);
  return useQuery<{ direction: string; min_sigma: number; from_date: string; total: number; movers: VolMover[]; note: string }>({
    queryKey: ['fno', 'historical', 'vol-movers', params.toString()],
    queryFn: () => apiFetch(`${BASE}/historical/vol-movers?${params.toString()}`),
    staleTime: 120_000,
  });
}

// ─── Historical: vol scatter data ────────────────────────────────────────────

export function useFnOVolScatter(fromDate = '2022-01-01', limit = 2000) {
  return useQuery<{ from_date: string; total: number; points: VolScatterPoint[] }>({
    queryKey: ['fno', 'historical', 'vol-scatter', fromDate, limit],
    queryFn: () => apiFetch(`${BASE}/historical/vol-scatter?from_date=${fromDate}&limit=${limit}`),
    staleTime: 300_000,
  });
}

// ─── Historical: vol regime distribution ─────────────────────────────────────

export function useFnOVolRegime() {
  return useQuery<{ buckets: VolRegimeBucket[]; interpretation: string }>({
    queryKey: ['fno', 'historical', 'vol-regime'],
    queryFn: () => apiFetch(`${BASE}/historical/vol-regime`),
    staleTime: 300_000,
  });
}

// ═══════════════════════════════════════════════════════════════════════════════
// US Market hooks
// ═══════════════════════════════════════════════════════════════════════════════

export function useUSSectorIndices() {
  return useQuery<{ status: string; indices: Record<string, { price: number; change: number; change_pct: number; volume: number; sector_name: string }> }>({
    queryKey: ['us', 'sector-indices'],
    queryFn: () => apiFetch(`${BASE}/us/sector-indices`),
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

export function useUSSymbols() {
  return useQuery<{ total_symbols: number; total_etfs: number; sectors: Record<string, { symbols: string[]; count: number }> }>({
    queryKey: ['us', 'symbols'],
    queryFn: () => apiFetch(`${BASE}/us/symbols`),
    staleTime: 600_000,
  });
}

export function useUSPipelineStatus() {
  return useQuery<{ pipeline_running: boolean; phase: string; ingest: any; compute: any; last_result: any }>({
    queryKey: ['us', 'pipeline', 'status'],
    queryFn: () => apiFetch(`${BASE}/us/pipeline/status`),
    refetchInterval: (query) => {
      const data = query.state.data;
      return data?.pipeline_running ? 4_000 : 15_000;
    },
    staleTime: 3_000,
  });
}

export function useUSPipelineRun() {
  const qc = useQueryClient();
  return useMutation<{ status: string; message: string }>({
    mutationFn: () => apiFetch(`${BASE}/us/pipeline/run`, { method: 'POST' }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['us'] }),
  });
}

export function useUSPredict(minProbability = 15, limit = 20) {
  return useQuery<{ status: string; market: string; total_symbols_analyzed: number; setups_found: number; setups: any[] }>({
    queryKey: ['us', 'predict', minProbability, limit],
    queryFn: () => apiFetch(`${BASE}/us/predict?min_probability=${minProbability}&limit=${limit}`),
    staleTime: 120_000,
  });
}

export function useUSQuotes(symbols: string) {
  return useQuery<{ status: string; quotes: Record<string, { price: number; change: number; change_pct: number; volume: number; name: string }> }>({
    queryKey: ['us', 'quotes', symbols],
    queryFn: () => apiFetch(`${BASE}/us/quotes?symbols=${encodeURIComponent(symbols)}`),
    enabled: !!symbols,
    refetchInterval: 60_000,
    staleTime: 30_000,
  });
}

// ─── US Historical: probability table ──────────────────────────────────────

export function useUSProbabilityTable(scoreField = 'composite_score', direction = 'bull') {
  return useQuery<ProbabilityTable>({
    queryKey: ['us', 'historical', 'probability', scoreField, direction],
    queryFn: () =>
      apiFetch(`${BASE}/us/historical/probability?score_field=${scoreField}&direction=${direction}`),
    staleTime: 60_000,
  });
}

// ─── US Historical: vol regime ─────────────────────────────────────────────

export function useUSVolRegime() {
  return useQuery<{ buckets: VolRegimeBucket[]; interpretation: string }>({
    queryKey: ['us', 'historical', 'vol-regime'],
    queryFn: () => apiFetch(`${BASE}/us/historical/vol-regime`),
    staleTime: 300_000,
  });
}

// ─── US Historical: calibration ────────────────────────────────────────────

export function useUSCalibration() {
  return useQuery<{ rows: CalibrationRow[] }>({
    queryKey: ['us', 'historical', 'calibration'],
    queryFn: () => apiFetch(`${BASE}/us/historical/calibration`),
    staleTime: 300_000,
  });
}
