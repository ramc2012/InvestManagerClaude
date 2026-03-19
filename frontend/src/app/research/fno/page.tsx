'use client';

import { useState, useMemo } from 'react';
import {
  RefreshCw, TrendingUp, TrendingDown, Activity, Clock,
  Filter, ChevronRight, ChevronDown, X, BarChart3, Zap, Target,
  AlertTriangle, Database, History, FlaskConical, ArrowUpRight,
  ArrowDownRight, Download, Globe,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  useFnOOverview, useFnOSectors, useFnOCandidates,
  useFnOPositions, useFnORefresh, useFnOSymbol,
  useFnOIngestStatus, useFnOProbabilityTable,
  useFnOFactorAnalysis, useFnOHistoricalMoves,
  useFnOCalibration, useFnOPipeline,
  useFnOVolMovers, useFnOVolScatter, useFnOVolRegime,
  useUSSectorIndices, useUSSymbols, useUSPipelineStatus,
  useUSPipelineRun, useUSPredict,
  useUSProbabilityTable, useUSVolRegime, useUSCalibration,
} from '@/hooks/use-fno-research';
import type {
  FnOCandidate, FnODirection, FnOFilters, FnOLane,
  FnOPaperPosition, FnOSectorStrength, RRGQuadrant,
  ProbabilityRow, HistoricalMove, CalibrationRow, FactorQuintile,
  VolMover, VolScatterPoint, VolRegimeBucket,
  USPrediction,
} from '@/types/fno-research';

// ─── Helpers ──────────────────────────────────────────────────────────────────

function fmt(n: number | null | undefined, d = 2) {
  if (n == null || !isFinite(n)) return '—';
  return n.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtPct(n: number | null | undefined, sign = true) {
  if (n == null || !isFinite(n)) return '—';
  const s = sign && n > 0 ? '+' : '';
  return `${s}${n.toFixed(2)}%`;
}

// ─── Shared primitives ────────────────────────────────────────────────────────

const QUADRANT_COLOR: Record<RRGQuadrant, string> = {
  Leading:   'text-emerald-400 bg-emerald-500/10 border-emerald-500/30',
  Improving: 'text-sky-400 bg-sky-500/10 border-sky-500/30',
  Weakening: 'text-amber-400 bg-amber-500/10 border-amber-500/30',
  Lagging:   'text-red-400 bg-red-500/10 border-red-500/30',
};

function scoreColor(s: number) {
  if (s >= 75) return 'text-emerald-400';
  if (s >= 60) return 'text-sky-400';
  if (s >= 45) return 'text-amber-400';
  return 'text-slate-500';
}
function retColor(v: number) {
  return v >= 5 ? 'text-emerald-300' : v >= 2 ? 'text-emerald-500' : v <= -5 ? 'text-red-300' : v <= -2 ? 'text-red-500' : 'text-slate-400';
}
function pctHitColor(v: number) {
  return v >= 60 ? 'text-emerald-300 font-bold' : v >= 40 ? 'text-sky-400' : v >= 25 ? 'text-amber-400' : 'text-slate-500';
}

function ScoreBadge({ value }: { value: number }) {
  const color =
    value >= 75 ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/40' :
    value >= 60 ? 'bg-sky-500/15 text-sky-300 border-sky-500/40' :
    value >= 45 ? 'bg-amber-500/15 text-amber-300 border-amber-500/40' :
                  'bg-slate-800 text-slate-500 border-slate-700';
  return (
    <span className={cn('inline-flex items-center rounded border px-1.5 py-0.5 text-xs font-mono font-bold', color)}>
      {value.toFixed(0)}
    </span>
  );
}

function ActionableDot({ active }: { active: boolean }) {
  return (
    <span className={cn('inline-block h-2 w-2 rounded-full', active ? 'bg-emerald-400 shadow-[0_0_6px_#34d399]' : 'bg-slate-700')} />
  );
}

function QuadrantBadge({ q }: { q: RRGQuadrant }) {
  return (
    <span className={cn('inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-mono font-semibold', QUADRANT_COLOR[q])}>
      {q}
    </span>
  );
}

// ─── Bar clock ────────────────────────────────────────────────────────────────

function BarClock({ clock, label }: { clock: { start: string; end: string; pct_complete: number; minutes_remaining: number }; label: string }) {
  return (
    <div className="flex items-center gap-2">
      <span className="text-[10px] text-slate-500 font-mono uppercase">{label}</span>
      <div className="flex items-center gap-1">
        <span className="text-[10px] text-slate-400 font-mono">{clock.start}–{clock.end}</span>
        <div className="relative h-1.5 w-16 rounded-full bg-slate-800 overflow-hidden">
          <div className="absolute left-0 top-0 h-full rounded-full bg-sky-500 transition-all" style={{ width: `${clock.pct_complete}%` }} />
        </div>
        <span className="text-[10px] text-slate-500 font-mono">{clock.minutes_remaining}m</span>
      </div>
    </div>
  );
}

// ─── Section wrapper ──────────────────────────────────────────────────────────

function Section({ title, subtitle, children, defaultOpen = true }: { title: string; subtitle?: string; children: React.ReactNode; defaultOpen?: boolean }) {
  const [collapsed, setCollapsed] = useState(!defaultOpen);
  return (
    <div className="rounded border border-slate-800 bg-slate-900/20">
      <button className="flex w-full items-center justify-between px-4 py-3 hover:bg-slate-800/30 transition-colors" onClick={() => setCollapsed(v => !v)}>
        <div className="flex items-center gap-3">
          <span className="font-mono text-xs font-semibold text-slate-300">{title}</span>
          {subtitle && <span className="text-[10px] font-mono text-slate-600">{subtitle}</span>}
        </div>
        {collapsed ? <ChevronRight className="h-3.5 w-3.5 text-slate-600" /> : <ChevronDown className="h-3.5 w-3.5 text-slate-600" />}
      </button>
      {!collapsed && <div className="px-4 pb-4">{children}</div>}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════════════════
// TAB: Live Research
// ══════════════════════════════════════════════════════════════════════════════

// Lookup helper: given a composite score + direction, return the historical probability row
function useProbLookup() {
  const { data: bullProb } = useFnOProbabilityTable('composite_score', 'bull');
  const { data: bearProb } = useFnOProbabilityTable('composite_score', 'bear');
  const hasData = (bullProb?.rows?.length ?? 0) > 0;
  const lookup = useMemo(() => {
    const map: Record<string, ProbabilityRow> = {};
    bullProb?.rows?.forEach(r => { map[`bull_${r.score_bucket}`] = r; });
    bearProb?.rows?.forEach(r => { map[`bear_${r.score_bucket}`] = r; });
    return map;
  }, [bullProb, bearProb]);
  const get = (score: number, direction: FnODirection): ProbabilityRow | null => {
    if (!hasData) return null;
    const dir = direction === 'bearish' ? 'bear' : 'bull';
    const bucket = Math.min(90, Math.floor(score / 10) * 10);
    return lookup[`${dir}_${bucket}`] ?? null;
  };
  return { get, hasData };
}

function LiveTab() {
  const [filters, setFilters] = useState<Partial<FnOFilters>>({ actionable: false });
  const [selectedSymbol, setSelectedSymbol] = useState<string | null>(null);
  const [showFilters, setShowFilters] = useState(false);

  const { data: overview, isLoading: overviewLoading } = useFnOOverview();
  const { data: candidates, isLoading: candLoading } = useFnOCandidates({ ...filters, limit: 80 });
  const refresh = useFnORefresh();
  const prob = useProbLookup();

  const SECTORS = useMemo(() => {
    if (!candidates?.candidates) return [];
    return Array.from(new Set(candidates.candidates.map(c => c.sector))).sort();
  }, [candidates]);

  return (
    <div className="space-y-4">
      {/* Action bar */}
      <div className="flex items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowFilters(v => !v)}
            className={cn('flex items-center gap-1.5 rounded border px-2.5 py-1.5 text-xs font-mono transition-colors',
              showFilters ? 'border-sky-500/40 bg-sky-500/10 text-sky-300' : 'border-slate-700 text-slate-400 hover:border-slate-600 hover:text-slate-300'
            )}
          >
            <Filter className="h-3 w-3" /> Filters
          </button>
        </div>
        <button
          onClick={() => refresh.mutate()}
          disabled={refresh.isPending}
          className={cn('flex items-center gap-1.5 rounded border px-2.5 py-1.5 text-xs font-mono transition-colors',
            refresh.isPending ? 'border-slate-700 text-slate-600 cursor-not-allowed' : 'border-emerald-600/40 bg-emerald-600/10 text-emerald-400 hover:bg-emerald-600/20'
          )}
        >
          <RefreshCw className={cn('h-3 w-3', refresh.isPending && 'animate-spin')} />
          {refresh.isPending ? 'Refreshing…' : 'Refresh Scores'}
        </button>
      </div>

      {/* Overview cards */}
      {overview && overview.status !== 'no_data' && (
        <div className="grid grid-cols-3 gap-3 md:grid-cols-6">
          <OverviewCard icon={<Zap className="h-3.5 w-3.5 text-amber-400" />} label="30m Signals" bull={overview.lanes.short_swing_30m.bullish_actionable} bear={overview.lanes.short_swing_30m.bearish_actionable} />
          <OverviewCard icon={<Target className="h-3.5 w-3.5 text-sky-400" />} label="60m Signals" bull={overview.lanes.swing_hourly.bullish_actionable} bear={overview.lanes.swing_hourly.bearish_actionable} />
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Positions</p>
            <p className="text-xl font-mono font-bold text-slate-200 mt-1">{overview.open_positions}<span className="text-xs text-slate-600">/5</span></p>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Leading</p>
            <p className="text-xl font-mono font-bold text-emerald-400 mt-1">{overview.sectors.leading.length}</p>
            <p className="text-[10px] font-mono text-slate-600 truncate">{overview.sectors.leading.slice(0,2).join(', ')||'—'}</p>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Universe</p>
            <p className="text-xl font-mono font-bold text-slate-200 mt-1">{overview.universe_size}</p>
            <p className="text-[10px] font-mono text-slate-600">{overview.trade_date ?? '—'}</p>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Refreshed</p>
            <p className="text-xs font-mono font-bold text-slate-400 mt-1">
              {overview.last_refresh ? new Date(overview.last_refresh).toLocaleTimeString('en-IN', { hour: '2-digit', minute: '2-digit' }) : '—'}
            </p>
          </div>
        </div>
      )}

      {!overviewLoading && overview?.status === 'no_data' && (
        <div className="flex items-center gap-3 rounded border border-amber-500/30 bg-amber-500/5 px-4 py-3">
          <AlertTriangle className="h-4 w-4 text-amber-400 shrink-0" />
          <p className="text-xs font-mono text-amber-300">No ranking data. Click <strong>Refresh Scores</strong> to compute.</p>
        </div>
      )}

      {showFilters && (
        <FilterBar filters={filters} onChange={setFilters} sectors={SECTORS} />
      )}

      <Section title="Sector Rotation" subtitle="Equal-weight baskets vs NIFTY50" defaultOpen>
        <SectorPanel onSelectSector={s => setFilters(f => ({ ...f, sector: s === f.sector ? null : s }))} />
      </Section>

      {/* ── Research Brief: top setups with probability context ── */}
      {candidates?.candidates && candidates.candidates.length > 0 && (
        <ResearchBrief
          candidates={candidates.candidates}
          overview={overview ?? null}
          prob={prob}
          onSelect={setSelectedSymbol}
        />
      )}

      <Section title="Open Paper Positions" subtitle="max 1/symbol · 5 total" defaultOpen>
        <PositionsPanel />
      </Section>

      <Section title="Ranked Candidates" subtitle={candidates ? `${candidates.total} symbols · ${prob.hasData ? 'hist. prob shown' : 'run historical ingest for prob'}` : '…'} defaultOpen>
        {candLoading ? (
          <div className="flex h-24 items-center justify-center text-slate-600 text-xs">Loading…</div>
        ) : !candidates?.candidates.length ? (
          <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No candidates. Run Refresh.</div>
        ) : (
          <CandidateTable candidates={candidates.candidates} onSelect={setSelectedSymbol} probGet={prob.get} hasHistData={prob.hasData} />
        )}
      </Section>

      {selectedSymbol && (
        <>
          <div className="fixed inset-0 z-40 bg-black/40 backdrop-blur-sm" onClick={() => setSelectedSymbol(null)} />
          <SymbolDrawer symbol={selectedSymbol} onClose={() => setSelectedSymbol(null)} />
        </>
      )}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════════════════
// TAB: Historical Analysis
// ══════════════════════════════════════════════════════════════════════════════

function HistoricalTab() {
  const [scoreField, setScoreField] = useState('composite_score');
  const [direction, setDirection] = useState<'bull' | 'bear'>('bull');
  const [factor, setFactor] = useState('rsi_14');
  const [moveMinRet, setMoveMinRet] = useState(5);
  const [volDir, setVolDir] = useState<'bull' | 'bear'>('bull');
  const [volMinSigma, setVolMinSigma] = useState(1.5);

  const { data: status, isLoading: statusLoading } = useFnOIngestStatus();
  const pipeline = useFnOPipeline();

  const { data: probData, isLoading: probLoading } = useFnOProbabilityTable(scoreField, direction);
  const { data: factorData, isLoading: factorLoading } = useFnOFactorAnalysis(factor, direction);
  const { data: movesData, isLoading: movesLoading } = useFnOHistoricalMoves({ minRet: moveMinRet, direction, limit: 200 });
  const { data: calibData, isLoading: calibLoading } = useFnOCalibration();
  const { data: volMoversData, isLoading: volMoversLoading } = useFnOVolMovers({ direction: volDir, minSigma: volMinSigma, limit: 60, fromDate: '2022-01-01' });
  const { data: scatterData, isLoading: scatterLoading } = useFnOVolScatter('2022-01-01', 1500);
  const { data: regimeData, isLoading: regimeLoading } = useFnOVolRegime();

  const hasData = (status?.total_ohlcv_bars ?? 0) > 1000;

  return (
    <div className="space-y-4">

      {/* ── Step 1: Data Setup ─────────────────────────────────────────── */}
      <Section title="Data Pipeline" subtitle="Ingest 10-year OHLCV + compute features (automated)" defaultOpen>
        <div className="space-y-4">
          {/* Status cards */}
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatusCard
              label="Pipeline"
              value={statusLoading ? '…' : (status?.phase ?? 'idle').toUpperCase()}
              sub={status?.pipeline_running
                ? status.phase === 'ingest'
                  ? `fetching ${status.symbols.current ?? '…'}`
                  : `${status.compute_progress?.done ?? 0} symbols computed`
                : hasData ? 'ready' : 'click Run to start'}
              ok={status?.phase === 'done' || (!status?.pipeline_running && hasData)}
              running={status?.pipeline_running}
            />
            <StatusCard
              label="OHLCV Bars"
              value={statusLoading ? '…' : (status?.total_ohlcv_bars ?? 0).toLocaleString('en-IN')}
              sub={`${status?.instruments_with_data ?? 0} instruments`}
              ok={hasData}
            />
            <StatusCard
              label="Symbols Ingested"
              value={statusLoading ? '…' : String(status?.symbols.done ?? 0)}
              sub={`of ${status?.symbols.total ?? 209}${status?.symbols.partial ? ` · ${status.symbols.partial} partial` : ''}${status?.symbols.failed ? ` · ${status.symbols.failed} failed` : ''}`}
              ok={(status?.symbols.done ?? 0) > 100}
              running={status?.phase === 'ingest'}
            />
            <StatusCard
              label="Features"
              value={status?.phase === 'compute'
                ? `${status.compute_progress?.done ?? 0}/${status.compute_progress?.total ?? '?'}`
                : hasData ? 'DONE' : 'PENDING'}
              sub={status?.compute_progress?.errors ? `${status.compute_progress.errors} errors` : 'features + labels'}
              ok={!status?.compute_running && hasData}
              running={status?.phase === 'compute'}
            />
          </div>

          {/* Ingest progress bar */}
          {status?.phase === 'ingest' && (
            <div className="space-y-1">
              <div className="flex justify-between text-[10px] font-mono text-slate-500">
                <span>Ingest: {status.symbols.done} done · {status.symbols.partial ?? 0} partial · {status.symbols.failed} failed · {status.symbols.pending} pending{status.symbols.current ? ` · fetching ${status.symbols.current}` : ''}</span>
                <span>{Math.round((status.symbols.done / (status.symbols.total || 209)) * 100)}%</span>
              </div>
              <div className="h-1 w-full rounded-full bg-slate-800">
                <div className="h-1 rounded-full bg-sky-500 transition-all duration-500" style={{ width: `${Math.round((status.symbols.done / (status.symbols.total || 209)) * 100)}%` }} />
              </div>
            </div>
          )}

          {/* Compute progress bar */}
          {status?.phase === 'compute' && (status.compute_progress?.total ?? 0) > 0 && (
            <div className="space-y-1">
              <div className="flex justify-between text-[10px] font-mono text-slate-500">
                <span>Compute: {status.compute_progress.done}/{status.compute_progress.total} symbols processed</span>
                <span>{Math.round((status.compute_progress.done / status.compute_progress.total) * 100)}%</span>
              </div>
              <div className="h-1 w-full rounded-full bg-slate-800">
                <div className="h-1 rounded-full bg-emerald-500 transition-all duration-500" style={{ width: `${Math.round((status.compute_progress.done / status.compute_progress.total) * 100)}%` }} />
              </div>
            </div>
          )}

          {/* Single action button */}
          <button
            onClick={() => pipeline.mutate({ force: false })}
            disabled={pipeline.isPending || status?.pipeline_running}
            className={cn('flex items-center gap-2 rounded border px-4 py-2.5 text-xs font-mono font-semibold transition-colors',
              (pipeline.isPending || status?.pipeline_running)
                ? 'border-slate-700 text-slate-600 cursor-not-allowed'
                : 'border-sky-600/40 bg-sky-600/10 text-sky-400 hover:bg-sky-600/20'
            )}
          >
            <Database className={cn('h-4 w-4', status?.pipeline_running && 'animate-pulse')} />
            {status?.pipeline_running
              ? status.phase === 'ingest'
                ? `Ingesting… (${status.symbols.done}/${status.symbols.total})`
                : `Computing… (${status.compute_progress?.done ?? 0}/${status.compute_progress?.total ?? '?'})`
              : 'Run Pipeline (Ingest + Compute)'}
          </button>

          <p className="text-[10px] font-mono text-slate-600 leading-relaxed">
            One click: fetches 10-year daily OHLCV for 209 symbols → computes RSI/ADX/ATR/BB/ROC/HV/profile levels + forward returns.<br />
            Ingest ~15–25 min (Fyers rate-limited) → compute ~5 min → all analytics tabs go live.
          </p>
        </div>
      </Section>

      {!hasData && (
        <div className="flex items-center gap-3 rounded border border-slate-700 bg-slate-900/40 px-4 py-3">
          <History className="h-4 w-4 text-slate-500 shrink-0" />
          <p className="text-xs font-mono text-slate-500">Run <strong>Ingest</strong> first to populate historical data, then <strong>Compute Features</strong>.</p>
        </div>
      )}

      {/* ── Score → Probability Table ─────────────────────────────────── */}
      <Section title="Score Bucket → Move Probability" subtitle="Which score range historically produced which move sizes?" defaultOpen={hasData}>
        <div className="space-y-3">
          {/* Controls */}
          <div className="flex flex-wrap gap-3 items-center">
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-slate-500 uppercase">Score</span>
              {(['composite_score','short_swing_score','swing_hourly_score'] as const).map(f => (
                <button key={f} onClick={() => setScoreField(f)}
                  className={cn('rounded border px-2 py-0.5 text-[11px] font-mono transition-colors',
                    scoreField === f ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-slate-700 text-slate-500 hover:text-slate-300'
                  )}>
                  {f === 'composite_score' ? 'Composite' : f === 'short_swing_score' ? '30m Lane' : '60m Lane'}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-slate-500 uppercase">Direction</span>
              {(['bull','bear'] as const).map(d => (
                <button key={d} onClick={() => setDirection(d)}
                  className={cn('rounded border px-2 py-0.5 text-[11px] font-mono transition-colors',
                    direction === d ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-slate-700 text-slate-500 hover:text-slate-300'
                  )}>
                  {d}
                </button>
              ))}
            </div>
          </div>

          {probLoading ? (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">Loading…</div>
          ) : !probData?.rows?.length ? (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No data — run Ingest + Compute first.</div>
          ) : (
            <ProbabilityTableView rows={probData.rows} direction={direction} />
          )}
        </div>
      </Section>

      {/* ── Factor Quintile Analysis ──────────────────────────────────── */}
      <Section title="Factor Quintile Analysis" subtitle="Does each indicator actually predict moves?" defaultOpen={hasData}>
        <div className="space-y-3">
          <div className="flex flex-wrap gap-2 items-center">
            <span className="text-[10px] font-mono text-slate-500 uppercase">Indicator</span>
            {['rsi_14','adx_14','roc_5','roc_20','bb_width','vol_ratio','weekly_poc_pct','monthly_poc_pct','composite_score'].map(f => (
              <button key={f} onClick={() => setFactor(f)}
                className={cn('rounded border px-2 py-0.5 text-[10px] font-mono transition-colors',
                  factor === f ? 'border-amber-500/40 bg-amber-500/15 text-amber-300' : 'border-slate-700 text-slate-600 hover:text-slate-400'
                )}>
                {f}
              </button>
            ))}
          </div>
          {factorLoading ? (
            <div className="flex h-16 items-center justify-center text-slate-600 text-xs">Loading…</div>
          ) : !factorData?.quintiles?.length ? (
            <div className="flex h-16 items-center justify-center text-slate-600 text-xs">No data.</div>
          ) : (
            <FactorQuintileView quintiles={factorData.quintiles} factor={factor} />
          )}
        </div>
      </Section>

      {/* ── Weight Calibration ────────────────────────────────────────── */}
      <Section title="Weight Calibration" subtitle="Factor correlation with 5-day forward return" defaultOpen={hasData}>
        {calibLoading ? (
          <div className="flex h-16 items-center justify-center text-slate-600 text-xs">Loading…</div>
        ) : !calibData?.rows?.length ? (
          <div className="flex h-16 items-center justify-center text-slate-600 text-xs">No data.</div>
        ) : (
          <CalibrationView rows={calibData.rows} />
        )}
      </Section>

      {/* ── Historical Moves Table ────────────────────────────────────── */}
      <Section title="Historical Big Moves" subtitle="Past moves with indicator context — assess patterns" defaultOpen={false}>
        <div className="space-y-3">
          <div className="flex flex-wrap gap-3 items-center">
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-slate-500">Min 5d move %</span>
              {[3,5,10,15].map(v => (
                <button key={v} onClick={() => setMoveMinRet(v)}
                  className={cn('rounded border px-2 py-0.5 text-[11px] font-mono',
                    moveMinRet === v ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-300' : 'border-slate-700 text-slate-500 hover:text-slate-300'
                  )}>
                  {v}%
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-slate-500">Direction</span>
              {(['bull','bear'] as const).map(d => (
                <button key={d} onClick={() => setDirection(d)}
                  className={cn('rounded border px-2 py-0.5 text-[11px] font-mono',
                    direction === d ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-slate-700 text-slate-500'
                  )}>
                  {d}
                </button>
              ))}
            </div>
            {movesData && <span className="text-[10px] font-mono text-slate-600">{movesData.total} matches</span>}
          </div>

          {movesLoading ? (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">Loading…</div>
          ) : !movesData?.moves?.length ? (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No moves found. Run Ingest + Compute first.</div>
          ) : (
            <HistoricalMovesTable moves={movesData.moves} />
          )}
        </div>
      </Section>

      {/* ── Vol-Adjusted Top Movers ───────────────────────────────────── */}
      <Section title="Vol-Adjusted Top Movers" subtitle="Largest sigma moves — high return per unit of volatility" defaultOpen={hasData}>
        <div className="space-y-3">
          <div className="flex flex-wrap gap-3 items-center">
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-slate-500">Direction</span>
              {(['bull','bear'] as const).map(d => (
                <button key={d} onClick={() => setVolDir(d)}
                  className={cn('rounded border px-2 py-0.5 text-[11px] font-mono',
                    volDir === d ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-slate-700 text-slate-500'
                  )}>
                  {d}
                </button>
              ))}
            </div>
            <div className="flex items-center gap-2">
              <span className="text-[10px] font-mono text-slate-500">Min σ</span>
              {[1.0, 1.5, 2.0, 2.5].map(v => (
                <button key={v} onClick={() => setVolMinSigma(v)}
                  className={cn('rounded border px-2 py-0.5 text-[11px] font-mono',
                    volMinSigma === v ? 'border-amber-500/40 bg-amber-500/15 text-amber-300' : 'border-slate-700 text-slate-500 hover:text-slate-300'
                  )}>
                  {v}σ
                </button>
              ))}
            </div>
            {volMoversData && <span className="text-[10px] font-mono text-slate-600">{volMoversData.total} instances found (2022–today)</span>}
          </div>
          <p className="text-[10px] font-mono text-slate-600">
            σ move = 5d return ÷ expected weekly move (HV20-derived). &gt;2σ = moved 2× its expected weekly swing.
            Low-HV + high-σ stocks are the most option P&amp;L efficient.
          </p>
          {volMoversLoading ? (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">Loading…</div>
          ) : !volMoversData?.movers?.length ? (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No data — run Compute Features first.</div>
          ) : (
            <VolMoversTable movers={volMoversData.movers} />
          )}
        </div>
      </Section>

      {/* ── HV20 vs 5d Return Scatter ─────────────────────────────────── */}
      <Section title="HV20 vs 5d Return Scatter" subtitle="Low-volatility, high-return quadrant = best option setups" defaultOpen={hasData}>
        {scatterLoading ? (
          <div className="flex h-48 items-center justify-center text-slate-600 text-xs">Loading scatter data…</div>
        ) : !scatterData?.points?.length ? (
          <div className="flex h-48 items-center justify-center text-slate-600 text-xs">No data — run Compute Features first.</div>
        ) : (
          <VolScatterChart points={scatterData.points} />
        )}
      </Section>

      {/* ── Vol Regime Distribution ───────────────────────────────────── */}
      <Section title="Vol Regime Distribution" subtitle="HV20/HV60 ratio across FnO universe" defaultOpen={hasData}>
        {regimeLoading ? (
          <div className="flex h-32 items-center justify-center text-slate-600 text-xs">Loading…</div>
        ) : !regimeData?.buckets?.length ? (
          <div className="flex h-32 items-center justify-center text-slate-600 text-xs">No data — run Compute Features first.</div>
        ) : (
          <VolRegimeDistribution buckets={regimeData.buckets} interpretation={regimeData.interpretation} />
        )}
      </Section>
    </div>
  );
}

// ── Sub-components for Historical tab ─────────────────────────────────────────

function StatusCard({ label, value, sub, ok, running }: { label: string; value: string; sub?: string; ok?: boolean; running?: boolean }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <p className="text-[10px] font-mono text-slate-500 uppercase">{label}</p>
      <p className={cn('text-sm font-mono font-bold mt-1', running ? 'text-amber-400 animate-pulse' : ok ? 'text-emerald-400' : 'text-slate-400')}>{value}</p>
      {sub && <p className="text-[10px] font-mono text-slate-600 mt-0.5 truncate">{sub}</p>}
    </div>
  );
}

function ProbabilityTableView({ rows, direction }: { rows: ProbabilityRow[]; direction: string }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-xs font-mono">
        <thead>
          <tr className="border-b border-slate-800">
            <th className="px-3 py-2 text-left text-[10px] text-slate-500 uppercase">Score Bucket</th>
            <th className="px-3 py-2 text-right text-[10px] text-slate-500 uppercase">N Signals</th>
            <th className="px-3 py-2 text-right text-[10px] text-emerald-600 uppercase">+3% / 3d</th>
            <th className="px-3 py-2 text-right text-[10px] text-emerald-500 uppercase">+5% / 5d</th>
            <th className="px-3 py-2 text-right text-[10px] text-sky-500 uppercase">+10% / 10d</th>
            <th className="px-3 py-2 text-right text-[10px] text-sky-400 uppercase">+20% / 15d</th>
            <th className="px-3 py-2 text-right text-[10px] text-slate-500 uppercase">Avg 5d Ret</th>
            <th className="px-3 py-2 text-right text-[10px] text-slate-500 uppercase">Avg MFE 5d</th>
            <th className="px-3 py-2 text-right text-[10px] text-slate-500 uppercase">Avg MAE 5d</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.score_bucket} className={cn('border-b border-slate-800/50 hover:bg-slate-800/20', r.score_bucket >= 70 && 'bg-emerald-500/5')}>
              <td className="px-3 py-2">
                <div className="flex items-center gap-2">
                  <div className="relative h-1.5 w-20 rounded bg-slate-800 overflow-hidden">
                    <div className={cn('absolute left-0 top-0 h-full rounded', r.score_bucket >= 70 ? 'bg-emerald-600' : r.score_bucket >= 50 ? 'bg-sky-600' : 'bg-slate-600')}
                      style={{ width: `${r.score_bucket + 10}%` }} />
                  </div>
                  <span className={cn('font-bold', r.score_bucket >= 70 ? 'text-emerald-400' : r.score_bucket >= 50 ? 'text-sky-400' : 'text-slate-500')}>
                    {r.score_bucket}–{r.score_bucket + 10}
                  </span>
                  {r.score_bucket >= 70 && <span className="text-[9px] text-emerald-600 border border-emerald-800 rounded px-1">ACTIONABLE</span>}
                </div>
              </td>
              <td className="px-3 py-2 text-right text-slate-400">{r.n.toLocaleString('en-IN')}</td>
              <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_3))}>{r.pct_3}%</td>
              <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_5))}>{r.pct_5}%</td>
              <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_10))}>{r.pct_10}%</td>
              <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_20))}>{r.pct_20}%</td>
              <td className={cn('px-3 py-2 text-right', retColor(r.avg_ret_5d))}>{fmtPct(r.avg_ret_5d)}</td>
              <td className="px-3 py-2 text-right text-slate-400">{fmtPct(r.avg_mfe_5d)}</td>
              <td className="px-3 py-2 text-right text-red-600/70">{fmtPct(r.avg_mae_5d)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="mt-2 text-[10px] font-mono text-slate-600">
        Each row: of all historical signals where the score fell in this decile bucket, what % actually hit the move target within the window.
        Higher score buckets should show higher hit-rates — use this to validate or adjust weightages.
      </p>
    </div>
  );
}

function FactorQuintileView({ quintiles, factor }: { quintiles: FactorQuintile[]; factor: string }) {
  const maxHit = Math.max(...quintiles.map(q => q.pct_hit), 1);
  return (
    <div className="space-y-2">
      <p className="text-[10px] font-mono text-slate-500 mb-2">
        Q1 = lowest 20% of <span className="text-amber-400">{factor}</span> values historically, Q5 = highest 20%.
        If Q5 has the highest hit-rate, the factor is monotonically predictive in the right direction.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-xs font-mono">
          <thead>
            <tr className="border-b border-slate-800">
              <th className="px-3 py-2 text-left text-[10px] text-slate-500">Quintile</th>
              <th className="px-3 py-2 text-right text-[10px] text-slate-500">Range</th>
              <th className="px-3 py-2 text-right text-[10px] text-slate-500">N</th>
              <th className="px-3 py-2 text-center text-[10px] text-slate-500">Hit-rate 5%</th>
              <th className="px-3 py-2 text-right text-[10px] text-slate-500">Avg 5d Ret</th>
              <th className="px-3 py-2 text-right text-[10px] text-slate-500">Avg MFE 5d</th>
            </tr>
          </thead>
          <tbody>
            {quintiles.map(q => (
              <tr key={q.quintile} className="border-b border-slate-800/50 hover:bg-slate-800/20">
                <td className="px-3 py-2">
                  <span className={cn('font-bold', q.pct_hit === maxHit ? 'text-emerald-400' : 'text-slate-400')}>
                    Q{q.quintile}
                  </span>
                  {q.pct_hit === maxHit && <span className="ml-1 text-[9px] text-emerald-600">BEST</span>}
                </td>
                <td className="px-3 py-2 text-right text-slate-500">{fmt(q.val_min)}–{fmt(q.val_max)}</td>
                <td className="px-3 py-2 text-right text-slate-400">{q.n.toLocaleString('en-IN')}</td>
                <td className="px-3 py-2">
                  <div className="flex items-center gap-2">
                    <div className="relative flex-1 h-2 rounded bg-slate-800 overflow-hidden">
                      <div className={cn('absolute left-0 top-0 h-full rounded', q.pct_hit === maxHit ? 'bg-emerald-500' : 'bg-sky-700')}
                        style={{ width: `${(q.pct_hit / maxHit) * 100}%` }} />
                    </div>
                    <span className={cn('w-12 text-right', pctHitColor(q.pct_hit))}>{q.pct_hit}%</span>
                  </div>
                </td>
                <td className={cn('px-3 py-2 text-right', retColor(q.avg_ret_5d))}>{fmtPct(q.avg_ret_5d)}</td>
                <td className="px-3 py-2 text-right text-slate-400">{fmtPct(q.avg_mfe_5d)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function CalibrationView({ rows }: { rows: CalibrationRow[] }) {
  const maxCorr = Math.max(...rows.map(r => Math.abs(r.corr_ret5d)), 0.001);
  return (
    <div className="space-y-2">
      <p className="text-[10px] font-mono text-slate-500 mb-3">
        Sorted by absolute Pearson correlation with 5-day forward return.
        Higher |corr| → stronger predictive signal → candidate for higher weight.
      </p>
      <div className="overflow-x-auto">
        <table className="w-full text-xs font-mono">
          <thead>
            <tr className="border-b border-slate-800">
              <th className="px-3 py-2 text-left text-[10px] text-slate-500">Factor</th>
              <th className="px-3 py-2 text-center text-[10px] text-slate-500">Correlation</th>
              <th className="px-3 py-2 text-right text-[10px] text-slate-500">Global Mean</th>
              <th className="px-3 py-2 text-right text-[10px] text-emerald-600">Mean on +5% Days</th>
              <th className="px-3 py-2 text-right text-[10px] text-red-600">Mean on -5% Days</th>
              <th className="px-3 py-2 text-center text-[10px] text-slate-500">Suggested Weight</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(r => {
              const absCorr = Math.abs(r.corr_ret5d);
              const suggestedWeight = Math.round((absCorr / maxCorr) * 25);
              return (
                <tr key={r.factor} className="border-b border-slate-800/50 hover:bg-slate-800/20">
                  <td className="px-3 py-2 font-semibold text-slate-300">{r.factor}</td>
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2">
                      <div className="relative flex-1 h-2 rounded bg-slate-800 overflow-hidden">
                        <div className={cn('absolute h-full rounded', r.corr_ret5d >= 0 ? 'bg-emerald-600' : 'bg-red-600')}
                          style={{ left: r.corr_ret5d < 0 ? `${50 - (absCorr / maxCorr * 50)}%` : '50%', width: `${absCorr / maxCorr * 50}%` }} />
                      </div>
                      <span className={cn('w-14 text-right font-bold', r.corr_ret5d >= 0 ? 'text-emerald-400' : 'text-red-400')}>{r.corr_ret5d.toFixed(4)}</span>
                    </div>
                  </td>
                  <td className="px-3 py-2 text-right text-slate-400">{fmt(r.global_mean)}</td>
                  <td className="px-3 py-2 text-right text-emerald-500">{fmt(r.mean_on_5pct_bull)}</td>
                  <td className="px-3 py-2 text-right text-red-500">{fmt(r.mean_on_5pct_bear)}</td>
                  <td className="px-3 py-2 text-center">
                    <span className={cn('rounded border px-1.5 py-0.5 text-[10px]',
                      suggestedWeight >= 20 ? 'border-emerald-600/40 text-emerald-400 bg-emerald-600/10' :
                      suggestedWeight >= 10 ? 'border-sky-600/40 text-sky-400 bg-sky-600/10' : 'border-slate-700 text-slate-500'
                    )}>
                      {suggestedWeight}%
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function HistoricalMovesTable({ moves }: { moves: HistoricalMove[] }) {
  return (
    <div className="overflow-x-auto max-h-96 overflow-y-auto">
      <table className="w-full text-[11px] font-mono">
        <thead className="sticky top-0 bg-slate-950">
          <tr className="border-b border-slate-800">
            <th className="px-2 py-2 text-left text-[10px] text-slate-500">Symbol</th>
            <th className="px-2 py-2 text-left text-[10px] text-slate-500">Date</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">Score</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">RSI</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">ADX</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">ROC5</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">VolRatio</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">BB%</th>
            <th className="px-2 py-2 text-right text-[10px] text-emerald-600">1d</th>
            <th className="px-2 py-2 text-right text-[10px] text-emerald-500">5d</th>
            <th className="px-2 py-2 text-right text-[10px] text-sky-400">10d</th>
            <th className="px-2 py-2 text-right text-[10px] text-sky-300">15d</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">MFE5</th>
          </tr>
        </thead>
        <tbody>
          {moves.map((m, i) => (
            <tr key={`${m.symbol}-${m.trade_date}-${i}`} className="border-b border-slate-800/40 hover:bg-slate-800/20">
              <td className="px-2 py-1.5 font-semibold text-slate-200">{m.symbol}</td>
              <td className="px-2 py-1.5 text-slate-500">{m.trade_date}</td>
              <td className="px-2 py-1.5 text-right"><ScoreBadge value={m.composite_score} /></td>
              <td className={cn('px-2 py-1.5 text-right', m.rsi_14 > 60 ? 'text-emerald-400' : m.rsi_14 < 40 ? 'text-red-400' : 'text-slate-400')}>{m.rsi_14.toFixed(0)}</td>
              <td className={cn('px-2 py-1.5 text-right', m.adx_14 > 25 ? 'text-emerald-400' : 'text-slate-500')}>{m.adx_14.toFixed(0)}</td>
              <td className={cn('px-2 py-1.5 text-right', m.roc_5 > 0 ? 'text-emerald-400' : 'text-red-400')}>{fmtPct(m.roc_5, true)}</td>
              <td className={cn('px-2 py-1.5 text-right', m.vol_ratio > 1.5 ? 'text-amber-400' : 'text-slate-500')}>{m.vol_ratio.toFixed(1)}x</td>
              <td className="px-2 py-1.5 text-right text-slate-400">{(m.bb_position * 100).toFixed(0)}%</td>
              <td className={cn('px-2 py-1.5 text-right', retColor(m.ret_1d))}>{fmtPct(m.ret_1d)}</td>
              <td className={cn('px-2 py-1.5 text-right font-semibold', retColor(m.ret_5d))}>{fmtPct(m.ret_5d)}</td>
              <td className={cn('px-2 py-1.5 text-right', retColor(m.ret_10d))}>{fmtPct(m.ret_10d)}</td>
              <td className={cn('px-2 py-1.5 text-right', retColor(m.ret_15d))}>{fmtPct(m.ret_15d)}</td>
              <td className="px-2 py-1.5 text-right text-emerald-600/80">{fmtPct(m.mfe_5d)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

// ─── Vol-Adjusted Movers Table ────────────────────────────────────────────────

function VolMoversTable({ movers }: { movers: VolMover[] }) {
  return (
    <div className="overflow-x-auto max-h-96 overflow-y-auto">
      <table className="w-full text-[11px] font-mono">
        <thead className="sticky top-0 bg-slate-950">
          <tr className="border-b border-slate-800">
            <th className="px-2 py-2 text-left text-[10px] text-slate-500">Symbol</th>
            <th className="px-2 py-2 text-left text-[10px] text-slate-500">Date</th>
            <th className="px-2 py-2 text-left text-[10px] text-slate-500">Sector</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">HV5</th>
            <th className="px-2 py-2 text-right text-[10px] text-sky-400">HV20</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">HV60</th>
            <th className="px-2 py-2 text-right text-[10px] text-amber-400">Regime</th>
            <th className="px-2 py-2 text-right text-[10px] text-emerald-400">5d Ret%</th>
            <th className="px-2 py-2 text-right text-[10px] text-emerald-300 font-bold">σ Move</th>
            <th className="px-2 py-2 text-right text-[10px] text-slate-500">Score</th>
          </tr>
        </thead>
        <tbody>
          {movers.map((m, i) => {
            const sigmaAbs = Math.abs(m.move_sigma_5d);
            const sigmaColor = sigmaAbs >= 3 ? 'text-emerald-300 font-bold' : sigmaAbs >= 2 ? 'text-emerald-400' : sigmaAbs >= 1.5 ? 'text-sky-400' : 'text-slate-400';
            const regimeColor = m.vol_regime < 0.9 ? 'text-emerald-400' : m.vol_regime > 1.1 ? 'text-amber-400' : 'text-slate-400';
            return (
              <tr key={`${m.symbol}-${m.trade_date}-${i}`} className="border-b border-slate-800/40 hover:bg-slate-800/20">
                <td className="px-2 py-1.5 font-semibold text-slate-200">{m.symbol}</td>
                <td className="px-2 py-1.5 text-slate-500">{m.trade_date}</td>
                <td className="px-2 py-1.5 text-slate-600 text-[10px]">{m.sector}</td>
                <td className="px-2 py-1.5 text-right text-slate-500">{m.hv_5.toFixed(1)}%</td>
                <td className="px-2 py-1.5 text-right text-sky-400 font-semibold">{m.hv_20.toFixed(1)}%</td>
                <td className="px-2 py-1.5 text-right text-slate-500">{m.hv_60.toFixed(1)}%</td>
                <td className={cn('px-2 py-1.5 text-right', regimeColor)}>{m.vol_regime.toFixed(2)}</td>
                <td className={cn('px-2 py-1.5 text-right', retColor(m.ret_5d))}>{fmtPct(m.ret_5d)}</td>
                <td className={cn('px-2 py-1.5 text-right text-base', sigmaColor)}>
                  {m.move_sigma_5d > 0 ? '+' : ''}{m.move_sigma_5d.toFixed(2)}σ
                </td>
                <td className="px-2 py-1.5 text-right"><ScoreBadge value={m.composite_score} /></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

// ─── HV20 vs Ret5d Scatter (SVG) ─────────────────────────────────────────────

function VolScatterChart({ points }: { points: VolScatterPoint[] }) {
  // SVG scatter: x = hv_20, y = ret_5d, colour = sigma
  const W = 560, H = 320;
  const PAD = { top: 20, right: 20, bottom: 40, left: 48 };
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;

  // Clamp extreme outliers for display
  const hv20s = points.map(p => p.hv_20).filter(v => v > 0 && v < 120);
  const rets  = points.map(p => p.ret_5d).filter(v => Math.abs(v) < 30);
  const xMin = 0, xMax = Math.min(100, Math.max(...hv20s, 50));
  const yMin = Math.max(-25, Math.min(...rets, -5));
  const yMax = Math.min(30,  Math.max(...rets, 10));

  const toX = (v: number) => PAD.left + ((Math.min(xMax, Math.max(xMin, v)) - xMin) / (xMax - xMin)) * plotW;
  const toY = (v: number) => PAD.top  + ((yMax - Math.min(yMax, Math.max(yMin, v))) / (yMax - yMin)) * plotH;

  // Colour by sigma magnitude
  const sigmaColor = (s: number) => {
    const a = Math.abs(s);
    if (a >= 3)   return '#34d399'; // emerald-400
    if (a >= 2)   return '#6ee7b7'; // emerald-300
    if (a >= 1.5) return '#38bdf8'; // sky-400
    if (a >= 1)   return '#94a3b8'; // slate-400
    return '#334155';               // slate-700
  };

  // X-axis gridlines
  const xTicks = [10, 20, 30, 40, 50, 60, 70, 80];
  const yTicks = [-20, -10, -5, 0, 5, 10, 20];

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-4 text-[10px] font-mono text-slate-600">
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-emerald-400"/>{'≥3σ'}</span>
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-emerald-300"/>{'2-3σ'}</span>
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-sky-400"/>{'1.5-2σ'}</span>
        <span className="flex items-center gap-1"><span className="inline-block h-2 w-2 rounded-full bg-slate-400"/>{'1-1.5σ'}</span>
        <span className="ml-4 text-slate-600">Ideal zone: top-left (low HV20, high return)</span>
      </div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full max-w-2xl rounded border border-slate-800 bg-slate-900/60" style={{ maxHeight: 340 }}>
        {/* Grid lines */}
        {xTicks.map(x => (
          <line key={`x${x}`} x1={toX(x)} y1={PAD.top} x2={toX(x)} y2={PAD.top + plotH} stroke="#1e293b" strokeWidth="1" />
        ))}
        {yTicks.map(y => (
          <line key={`y${y}`} x1={PAD.left} y1={toY(y)} x2={PAD.left + plotW} y2={toY(y)}
            stroke={y === 0 ? '#334155' : '#1e293b'} strokeWidth={y === 0 ? 1.5 : 1} strokeDasharray={y === 0 ? '' : '3,3'} />
        ))}
        {/* Axes */}
        <line x1={PAD.left} y1={PAD.top + plotH} x2={PAD.left + plotW} y2={PAD.top + plotH} stroke="#475569" strokeWidth="1"/>
        <line x1={PAD.left} y1={PAD.top} x2={PAD.left} y2={PAD.top + plotH} stroke="#475569" strokeWidth="1"/>
        {/* Y=0 zero line */}
        <line x1={PAD.left} y1={toY(0)} x2={PAD.left + plotW} y2={toY(0)} stroke="#334155" strokeWidth="1.5"/>
        {/* Ideal quadrant shading: low HV (<25%), high ret (>5%) */}
        <rect x={PAD.left} y={PAD.top} width={toX(25) - PAD.left} height={toY(5) - PAD.top}
          fill="#10b981" fillOpacity="0.05" />
        <text x={PAD.left + 4} y={PAD.top + 12} fill="#10b981" fillOpacity="0.5" fontSize="9" fontFamily="monospace">Ideal Zone</text>
        {/* Data points */}
        {points.map((p, i) => (
          <circle
            key={i}
            cx={toX(p.hv_20)}
            cy={toY(p.ret_5d)}
            r="2.5"
            fill={sigmaColor(p.move_sigma_5d)}
            fillOpacity="0.65"
          />
        ))}
        {/* X-axis labels */}
        {xTicks.filter((_, i) => i % 2 === 0).map(x => (
          <text key={`xl${x}`} x={toX(x)} y={PAD.top + plotH + 14} textAnchor="middle" fill="#64748b" fontSize="9" fontFamily="monospace">{x}%</text>
        ))}
        {/* Y-axis labels */}
        {yTicks.map(y => (
          <text key={`yl${y}`} x={PAD.left - 6} y={toY(y) + 3} textAnchor="end" fill="#64748b" fontSize="9" fontFamily="monospace">{y}%</text>
        ))}
        {/* Axis labels */}
        <text x={PAD.left + plotW / 2} y={H - 4} textAnchor="middle" fill="#475569" fontSize="10" fontFamily="monospace">HV20 (annualised vol %)</text>
        <text x={10} y={PAD.top + plotH / 2} textAnchor="middle" fill="#475569" fontSize="10" fontFamily="monospace"
          transform={`rotate(-90, 10, ${PAD.top + plotH / 2})`}>5d Return %</text>
      </svg>
      <p className="text-[10px] font-mono text-slate-600">{points.length.toLocaleString('en-IN')} data points (2022–today). Emerald dots = 2σ+ moves. Top-left cluster = best option setups.</p>
    </div>
  );
}

// ─── Vol Regime Distribution (bar chart) ─────────────────────────────────────

function VolRegimeDistribution({ buckets, interpretation }: { buckets: VolRegimeBucket[]; interpretation: string }) {
  const maxCount = Math.max(...buckets.map(b => b.count), 1);
  const bucketColor = (label: string) => {
    if (label.startsWith('<'))  return 'bg-sky-600';
    if (label === '0.7-0.9')    return 'bg-emerald-600';
    if (label === '0.9-1.1')    return 'bg-slate-600';
    if (label === '1.1-1.3')    return 'bg-amber-600';
    return 'bg-red-600';
  };
  const bucketLabel = (label: string) => {
    if (label.startsWith('<0.7'))    return { text: label, hint: 'Deep Contraction', color: 'text-sky-400' };
    if (label === '0.7-0.9')         return { text: label, hint: '▲ Best Entry Window', color: 'text-emerald-400' };
    if (label === '0.9-1.1')         return { text: label, hint: 'Neutral', color: 'text-slate-400' };
    if (label === '1.1-1.3')         return { text: label, hint: 'Expanding', color: 'text-amber-400' };
    return { text: label, hint: 'High Expansion', color: 'text-red-400' };
  };

  return (
    <div className="space-y-4">
      <div className="grid grid-cols-5 gap-3">
        {buckets.map(b => {
          const { text, hint, color } = bucketLabel(b.bucket);
          const barHeight = Math.round((b.count / maxCount) * 100);
          return (
            <div key={b.bucket} className="flex flex-col items-center gap-2">
              {/* Bar */}
              <div className="relative w-full h-24 flex items-end">
                <div className={cn('w-full rounded-t transition-all', bucketColor(b.bucket))}
                  style={{ height: `${barHeight}%`, minHeight: b.count > 0 ? 4 : 0 }} />
              </div>
              {/* Labels */}
              <div className="text-center space-y-0.5">
                <p className={cn('text-[11px] font-mono font-bold', color)}>{text}</p>
                <p className="text-[9px] font-mono text-slate-600">{hint}</p>
                <p className="text-xs font-mono text-slate-300 font-bold">{b.count.toLocaleString('en-IN')}</p>
                <p className="text-[10px] font-mono text-slate-500">{b.pct_of_universe.toFixed(1)}%</p>
              </div>
              {/* Forward return + hit-rate */}
              <div className="w-full rounded border border-slate-800 bg-slate-900/60 px-2 py-1.5 text-center">
                <p className={cn('text-[11px] font-mono font-bold', b.avg_ret_5d >= 2 ? 'text-emerald-400' : b.avg_ret_5d <= -1 ? 'text-red-400' : 'text-slate-400')}>
                  {b.avg_ret_5d > 0 ? '+' : ''}{b.avg_ret_5d.toFixed(2)}%
                </p>
                <p className="text-[9px] font-mono text-slate-600">avg 5d ret</p>
                <p className={cn('text-[11px] font-mono font-bold mt-0.5', pctHitColor(b.hit_rate_5pct))}>{b.hit_rate_5pct}%</p>
                <p className="text-[9px] font-mono text-slate-600">hit +5%</p>
              </div>
            </div>
          );
        })}
      </div>
      <p className="text-[10px] font-mono text-slate-600 leading-relaxed">{interpretation}</p>
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════════════════
// Shared sub-components (used by Live tab)
// ══════════════════════════════════════════════════════════════════════════════

function SectorPanel({ onSelectSector }: { onSelectSector: (s: string | null) => void }) {
  const { data, isLoading } = useFnOSectors();
  if (isLoading) return <div className="flex h-24 items-center justify-center text-slate-600 text-xs">Loading sectors…</div>;
  if (!data?.length) return <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No sector data. Run Refresh.</div>;

  const byQ: Record<RRGQuadrant, FnOSectorStrength[]> = { Leading:[], Improving:[], Weakening:[], Lagging:[] };
  for (const s of data) byQ[s.rrg_quadrant as RRGQuadrant]?.push(s);

  return (
    <div className="grid grid-cols-4 gap-3">
      {(['Leading','Improving','Weakening','Lagging'] as RRGQuadrant[]).map(q => (
        <div key={q} className="rounded border border-slate-800 bg-slate-900/40 p-3">
          <QuadrantBadge q={q} />
          <div className="mt-2 space-y-1">
            {byQ[q].map(s => (
              <button key={s.sector} onClick={() => onSelectSector(s.sector)}
                className="flex w-full items-center justify-between gap-2 rounded px-1.5 py-1 text-[11px] font-mono text-slate-400 hover:bg-slate-800 hover:text-slate-200 transition-colors">
                <span className="truncate">{s.sector}</span>
                <span className={cn('text-[10px] shrink-0', s.basket_return_1d >= 0 ? 'text-emerald-400' : 'text-red-400')}>
                  {fmtPct(s.basket_return_1d)}
                </span>
              </button>
            ))}
            {byQ[q].length === 0 && <p className="text-[10px] text-slate-700 px-1.5">—</p>}
          </div>
        </div>
      ))}
    </div>
  );
}

// ── Research Brief: synthesizes sector rotation + probability-ranked setups ──

function ResearchBrief({
  candidates, overview, prob, onSelect,
}: {
  candidates: FnOCandidate[];
  overview: { sectors: { leading: string[]; improving: string[] } } | null;
  prob: ReturnType<typeof useProbLookup>;
  onSelect: (s: string) => void;
}) {
  // Score candidates by probability × composite_score
  const ranked = useMemo(() => {
    return candidates
      .filter(c => c.short_swing_actionable || c.swing_hourly_actionable)
      .map(c => {
        const row = prob.get(c.composite_score, c.direction);
        const hitPct = row?.pct_5 ?? null;
        const probScore = hitPct != null ? (c.composite_score / 100) * hitPct : c.composite_score / 100;
        return { ...c, hitPct, probScore };
      })
      .sort((a, b) => b.probScore - a.probScore)
      .slice(0, 5);
  }, [candidates, prob]);

  const leadingSectors = overview?.sectors.leading ?? [];
  const improvingSectors = overview?.sectors.improving ?? [];
  const hasSectorTrend = leadingSectors.length > 0 || improvingSectors.length > 0;
  const hasSetups = ranked.length > 0;

  if (!hasSectorTrend && !hasSetups) return null;

  return (
    <div className="rounded border border-emerald-500/20 bg-emerald-500/5 p-4 space-y-3">
      <div className="flex items-center gap-2">
        <FlaskConical className="h-3.5 w-3.5 text-emerald-400" />
        <span className="font-mono text-xs font-bold text-emerald-300">Today&apos;s Research Brief</span>
        {prob.hasData && <span className="text-[10px] font-mono text-emerald-700 border border-emerald-700/40 rounded px-1.5 py-0.5">prob-ranked</span>}
        {!prob.hasData && <span className="text-[10px] font-mono text-slate-700 border border-slate-700/40 rounded px-1.5 py-0.5">run hist. ingest for probabilities</span>}
      </div>

      {/* Sector context */}
      {hasSectorTrend && (
        <div className="flex flex-wrap gap-2 items-center">
          <span className="text-[10px] font-mono text-slate-500 uppercase">Sectors:</span>
          {leadingSectors.map(s => (
            <span key={s} className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-emerald-500/30 bg-emerald-500/10 text-emerald-400">▲ {s}</span>
          ))}
          {improvingSectors.map(s => (
            <span key={s} className="text-[10px] font-mono px-1.5 py-0.5 rounded border border-sky-500/30 bg-sky-500/10 text-sky-400">↗ {s}</span>
          ))}
        </div>
      )}

      {/* Top setups */}
      {hasSetups && (
        <div className="space-y-1.5">
          <p className="text-[10px] font-mono text-slate-500 uppercase">Top Swing Setups{prob.hasData ? ' · sorted by hist. prob × score' : ' · sorted by score'}</p>
          <div className="grid grid-cols-1 gap-1.5 md:grid-cols-2 lg:grid-cols-3">
            {ranked.map(c => (
              <button
                key={c.symbol}
                onClick={() => onSelect(c.symbol)}
                className="flex items-center justify-between rounded border border-slate-700/60 bg-slate-900/60 px-3 py-2 hover:border-emerald-500/30 hover:bg-emerald-500/5 transition-colors text-left"
              >
                <div className="flex items-center gap-2 min-w-0">
                  {c.direction === 'bullish'
                    ? <ArrowUpRight className="h-3.5 w-3.5 text-emerald-400 shrink-0"/>
                    : <ArrowDownRight className="h-3.5 w-3.5 text-red-400 shrink-0"/>}
                  <div className="min-w-0">
                    <div className="font-mono text-xs font-bold text-slate-200">{c.symbol}</div>
                    <div className="text-[10px] font-mono text-slate-600 truncate">{c.sector}</div>
                  </div>
                </div>
                <div className="flex items-center gap-2 shrink-0 ml-2">
                  <ScoreBadge value={c.composite_score} />
                  {c.hitPct != null && (
                    <span className={cn('font-mono text-[10px] font-bold', pctHitColor(c.hitPct))}>
                      {c.hitPct}%
                    </span>
                  )}
                  {(c.short_swing_actionable || c.swing_hourly_actionable) && (
                    <span className="text-[10px] font-mono text-emerald-600 border border-emerald-600/30 rounded px-1">GO</span>
                  )}
                </div>
              </button>
            ))}
          </div>
          {prob.hasData && (
            <p className="text-[10px] font-mono text-slate-700">
              % = historical rate of 5%+ move in 5 days at that score bucket · <span className="text-emerald-700">green ≥60%</span> · <span className="text-sky-700">blue ≥40%</span>
            </p>
          )}
        </div>
      )}
    </div>
  );
}

function CandidateTable({
  candidates, onSelect, probGet, hasHistData,
}: {
  candidates: FnOCandidate[];
  onSelect: (s: string) => void;
  probGet: (score: number, dir: FnODirection) => ProbabilityRow | null;
  hasHistData: boolean;
}) {
  return (
    <div className="rounded border border-slate-800 overflow-hidden">
      <table className="w-full">
        <thead>
          <tr className="border-b border-slate-800 bg-slate-900/60">
            <th className="px-3 py-2 text-left text-[10px] font-mono text-slate-500 uppercase">Symbol</th>
            <th className="px-3 py-2 text-right text-[10px] font-mono text-slate-500 uppercase">Price</th>
            <th className="px-3 py-2 text-center text-[10px] font-mono text-slate-500 uppercase">Score</th>
            <th className="px-3 py-2 text-center text-[10px] font-mono text-slate-500 uppercase"><span className="flex items-center justify-center gap-1"><Zap className="h-2.5 w-2.5 text-amber-400"/>30m</span></th>
            <th className="px-3 py-2 text-center text-[10px] font-mono text-slate-500 uppercase"><span className="flex items-center justify-center gap-1"><Target className="h-2.5 w-2.5 text-sky-400"/>60m</span></th>
            {hasHistData && <th className="px-3 py-2 text-center text-[10px] font-mono text-slate-500 uppercase">5d Hit%</th>}
            <th className="w-8"/>
          </tr>
        </thead>
        <tbody>
          {candidates.map(c => {
            const row = probGet(c.composite_score, c.direction);
            return (
              <tr key={c.symbol} className="border-b border-slate-800/60 hover:bg-slate-800/30 cursor-pointer transition-colors" onClick={() => onSelect(c.symbol)}>
                <td className="px-3 py-2">
                  <div className="flex items-center gap-2">
                    {c.direction === 'bullish' ? <TrendingUp className="h-3 w-3 text-emerald-400 shrink-0"/> : c.direction === 'bearish' ? <TrendingDown className="h-3 w-3 text-red-400 shrink-0"/> : <Activity className="h-3 w-3 text-slate-500 shrink-0"/>}
                    <span className="font-mono text-xs text-slate-200 font-semibold">{c.symbol}</span>
                  </div>
                  <div className="text-[10px] text-slate-600 ml-5">{c.sector}</div>
                </td>
                <td className="px-3 py-2 text-right"><span className="font-mono text-xs text-slate-300">{fmt(c.ltp)}</span><div className="text-[10px] text-slate-600">ATR {fmtPct(c.atr_pct)}</div></td>
                <td className="px-3 py-2 text-center"><ScoreBadge value={c.composite_score}/></td>
                <td className="px-3 py-2 text-center"><div className="flex items-center justify-center gap-1.5"><ActionableDot active={c.short_swing_actionable}/><span className={cn('font-mono text-xs', scoreColor(c.short_swing_score))}>{c.short_swing_score.toFixed(0)}</span></div></td>
                <td className="px-3 py-2 text-center"><div className="flex items-center justify-center gap-1.5"><ActionableDot active={c.swing_hourly_actionable}/><span className={cn('font-mono text-xs', scoreColor(c.swing_hourly_score))}>{c.swing_hourly_score.toFixed(0)}</span></div></td>
                {hasHistData && (
                  <td className="px-3 py-2 text-center">
                    {row ? (
                      <div className="flex flex-col items-center">
                        <span className={cn('font-mono text-xs font-bold', pctHitColor(row.pct_5))}>{row.pct_5}%</span>
                        <span className="text-[9px] font-mono text-slate-700">n={row.n}</span>
                      </div>
                    ) : <span className="text-slate-700 text-xs">—</span>}
                  </td>
                )}
                <td className="px-3 py-2 text-right"><ChevronRight className="ml-auto h-3.5 w-3.5 text-slate-600"/></td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function PositionsPanel() {
  const { data } = useFnOPositions('open');
  if (!data?.positions?.length) return <div className="flex h-16 items-center justify-center text-slate-600 text-xs">No open positions.</div>;
  return (
    <div className="grid grid-cols-1 gap-2 md:grid-cols-2 lg:grid-cols-3">
      {data.positions.map(p => (
        <div key={p.id} className="rounded border border-sky-500/20 bg-sky-500/5 p-3 text-[11px] font-mono">
          <div className="flex items-center justify-between">
            <span className="text-slate-200 font-semibold">{p.symbol}</span>
            <span className={p.direction==='long'?'text-emerald-400':'text-red-400'}>{p.direction.toUpperCase()}</span>
          </div>
          <div className="mt-1 text-slate-500 space-y-0.5">
            <div>{p.lane==='short_swing_30m'?'30m':'60m'} · {p.option_type} {fmt(p.strike)}</div>
            <div>Entry: {fmt(p.underlying_entry_price)} · Exp: {p.expiry}</div>
            <div>{p.sessions_held}/{p.max_sessions} sessions</div>
          </div>
        </div>
      ))}
    </div>
  );
}

function SymbolDrawer({ symbol, onClose }: { symbol: string; onClose: () => void }) {
  const { data, isLoading } = useFnOSymbol(symbol);
  return (
    <div className="fixed inset-y-0 right-0 z-50 w-[400px] border-l border-slate-800 bg-[#020617] shadow-2xl overflow-y-auto">
      <div className="flex items-center justify-between border-b border-slate-800 px-5 py-3">
        <div>
          <h3 className="font-mono text-sm font-bold text-slate-100">{symbol}</h3>
          {data && <p className="text-[11px] text-slate-500">{data.name} · {data.sector}</p>}
        </div>
        <button onClick={onClose} className="rounded p-1 text-slate-500 hover:bg-slate-800 hover:text-slate-300"><X className="h-4 w-4"/></button>
      </div>
      {isLoading ? <div className="flex h-32 items-center justify-center text-slate-600 text-xs">Loading…</div>
      : !data ? <div className="flex h-32 items-center justify-center text-slate-600 text-xs">No data</div>
      : (
        <div className="p-5 space-y-4">
          {data.latest && (
            <>
              <div className="grid grid-cols-2 gap-2">
                {[['LTP', fmt(data.latest.ltp)],['ATR%', fmtPct(data.latest.atr_pct)],['Direction', data.latest.direction],['Composite', data.latest.composite_score?.toFixed(1)]].map(([l,v]) => (
                  <div key={l} className="rounded border border-slate-800 bg-slate-900/40 px-3 py-2">
                    <p className="text-[10px] text-slate-600 font-mono uppercase">{l}</p>
                    <p className="text-sm font-mono font-semibold text-slate-200 mt-0.5">{v}</p>
                  </div>
                ))}
              </div>
              <div className="rounded border border-slate-800 bg-slate-900/60 p-3 space-y-2">
                {[['30m Short Swing', data.latest.short_swing_score, data.latest.short_swing_actionable],['60m Swing', data.latest.swing_hourly_score, data.latest.swing_hourly_actionable]].map(([l,s,a]) => (
                  <div key={String(l)} className="flex items-center gap-2">
                    <ActionableDot active={Boolean(a)}/>
                    <span className="text-[11px] font-mono text-slate-400 w-32">{String(l)}</span>
                    <div className="relative flex-1 h-1.5 rounded-full bg-slate-800 overflow-hidden">
                      <div className={cn('absolute left-0 top-0 h-full rounded-full', Number(s)>=70?'bg-emerald-500':Number(s)>=50?'bg-sky-500':'bg-slate-600')} style={{width:`${Number(s)}%`}}/>
                    </div>
                    <span className={cn('text-[11px] font-mono font-bold w-8 text-right', scoreColor(Number(s)))}>{Number(s).toFixed(0)}</span>
                  </div>
                ))}
              </div>
              {data.latest.factors && (
                <div className="space-y-1.5">
                  <p className="text-[10px] uppercase tracking-widest text-slate-500 font-mono">Factors</p>
                  {Object.entries(data.latest.factors).map(([k,v]) => (
                    <div key={k} className="flex items-center gap-2">
                      <span className="w-44 text-[10px] font-mono text-slate-500 capitalize">{k.replace(/_/g,' ')}</span>
                      <div className="relative flex-1 h-1 rounded-full bg-slate-800 overflow-hidden">
                        <div className={cn('absolute left-0 top-0 h-full rounded-full', Number(v)>=70?'bg-emerald-600':Number(v)>=50?'bg-sky-600':'bg-slate-600')} style={{width:`${Number(v)}%`}}/>
                      </div>
                      <span className="text-[10px] font-mono text-slate-500 w-8 text-right">{Number(v).toFixed(0)}</span>
                    </div>
                  ))}
                </div>
              )}
              <div className="grid grid-cols-2 gap-3">
                {[['Weekly', data.latest.weekly_vah, data.latest.weekly_poc, data.latest.weekly_val],['Monthly', data.latest.monthly_vah, data.latest.monthly_poc, data.latest.monthly_val]].map(([label, vah, poc, val]) => (
                  <div key={String(label)} className="rounded border border-slate-800 bg-slate-900/40 p-3">
                    <p className="text-[10px] text-slate-500 font-mono uppercase mb-1">{String(label)} Profile</p>
                    {[['VAH', vah],['POC', poc],['VAL', val]].map(([n,v]) => (
                      <div key={String(n)} className="flex justify-between text-[10px] font-mono">
                        <span className="text-slate-600">{String(n)}</span>
                        <span className="text-slate-300">{fmt(Number(v))}</span>
                      </div>
                    ))}
                  </div>
                ))}
              </div>
            </>
          )}
          {data.open_positions.length>0 && (
            <div>
              <p className="text-[10px] uppercase tracking-widest text-slate-500 font-mono mb-2">Open</p>
              {data.open_positions.map(p=>(
                <div key={p.id} className="rounded border border-sky-500/20 bg-sky-500/5 p-2 text-[10px] font-mono text-slate-400">
                  {p.direction.toUpperCase()} {p.option_type} {fmt(p.strike)} · {p.sessions_held}/{p.max_sessions}sess
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function OverviewCard({ icon, label, bull, bear }: { icon: React.ReactNode; label: string; bull: number; bear: number }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <div className="flex items-center gap-1.5 mb-1">{icon}<p className="text-[10px] font-mono text-slate-500 uppercase">{label}</p></div>
      <div className="flex items-baseline gap-2">
        <span className="text-lg font-mono font-bold text-emerald-400">{bull}</span><span className="text-[10px] text-slate-600">bull</span>
        <span className="text-lg font-mono font-bold text-red-400">{bear}</span><span className="text-[10px] text-slate-600">bear</span>
      </div>
    </div>
  );
}

function FilterBar({ filters, onChange, sectors }: { filters: Partial<FnOFilters>; onChange: (f: Partial<FnOFilters>) => void; sectors: string[] }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded border border-slate-800 bg-slate-900/40 px-4 py-3">
      <div className="flex items-center gap-2">
        <span className="text-[10px] font-mono text-slate-600 uppercase">Direction</span>
        {(['bullish','bearish'] as FnODirection[]).map(d=>(
          <button key={d} onClick={()=>onChange({...filters,direction:filters.direction===d?null:d})}
            className={cn('rounded border px-2 py-0.5 text-[11px] font-mono',filters.direction===d?'border-sky-500/40 bg-sky-500/15 text-sky-300':'border-slate-700 text-slate-500 hover:text-slate-300')}>
            {d}
          </button>
        ))}
      </div>
      <div className="flex items-center gap-2">
        <span className="text-[10px] font-mono text-slate-600 uppercase">Lane</span>
        {(['short_swing_30m','swing_hourly'] as FnOLane[]).map(l=>(
          <button key={l} onClick={()=>onChange({...filters,lane:filters.lane===l?null:l})}
            className={cn('rounded border px-2 py-0.5 text-[11px] font-mono',filters.lane===l?'border-sky-500/40 bg-sky-500/15 text-sky-300':'border-slate-700 text-slate-500 hover:text-slate-300')}>
            {l==='short_swing_30m'?'30m':'60m'}
          </button>
        ))}
      </div>
      <select value={filters.sector??''} onChange={e=>onChange({...filters,sector:e.target.value||null})}
        className="rounded border border-slate-700 bg-slate-800 px-2 py-1 text-xs font-mono text-slate-300 focus:outline-none">
        <option value="">All sectors</option>
        {sectors.map(s=><option key={s} value={s}>{s}</option>)}
      </select>
      <label className="flex items-center gap-2 cursor-pointer">
        <div className={cn('relative h-4 w-7 rounded-full transition-colors',filters.actionable?'bg-emerald-600':'bg-slate-700')} onClick={()=>onChange({...filters,actionable:!filters.actionable})}>
          <div className={cn('absolute top-0.5 h-3 w-3 rounded-full bg-white transition-transform',filters.actionable?'translate-x-3.5':'translate-x-0.5')}/>
        </div>
        <span className="text-xs font-mono text-slate-400">Actionable</span>
      </label>
      {(filters.direction||filters.lane||filters.sector||filters.actionable)&&(
        <button onClick={()=>onChange({actionable:false})} className="text-[10px] font-mono text-slate-600 hover:text-slate-400 flex items-center gap-1">
          <X className="h-3 w-3"/>Clear
        </button>
      )}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════════════════
// US Market Tab
// ══════════════════════════════════════════════════════════════════════════════

function USMarketTab() {
  const { data: sectorIndices, isLoading: indicesLoading } = useUSSectorIndices();
  const { data: usSymbols } = useUSSymbols();
  const { data: pipelineStatus } = useUSPipelineStatus();
  const { data: predictions, isLoading: predictLoading } = useUSPredict(10, 50);
  const pipelineRun = useUSPipelineRun();

  // Sort predictions by probability descending
  const sortedSetups = useMemo(() => {
    if (!predictions?.setups) return [];
    return [...predictions.setups].sort(
      (a: any, b: any) => (b.probability_5pct_5d ?? 0) - (a.probability_5pct_5d ?? 0)
    );
  }, [predictions]);

  // Statistics
  const stats = useMemo(() => {
    if (!predictions) return null;
    const setups = predictions.setups ?? [];
    const strong = setups.filter((s: any) => s.assessment === 'STRONG_SETUP').length;
    const avgProb = setups.length > 0
      ? setups.reduce((acc: number, s: any) => acc + (s.probability_5pct_5d ?? 0), 0) / setups.length
      : 0;
    return {
      totalAnalyzed: predictions.total_symbols_analyzed ?? 0,
      setupsFound: predictions.setups_found ?? 0,
      strongSetups: strong,
      avgProbability: avgProb,
    };
  }, [predictions]);

  // Assessment color helper
  const assessmentStyle = (assessment: string) => {
    if (assessment === 'STRONG_SETUP') return 'text-emerald-400 bg-emerald-500/10 border-emerald-500/30';
    if (assessment === 'MODERATE')     return 'text-sky-400 bg-sky-500/10 border-sky-500/30';
    return 'text-slate-500 bg-slate-800 border-slate-700';
  };

  return (
    <div className="space-y-4">

      {/* ── Pipeline Status ─────────────────────────────────────────────── */}
      <Section title="US Data Pipeline" subtitle="Ingest S&P 500 data from Yahoo Finance + compute features" defaultOpen>
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatusCard
              label="Pipeline"
              value={pipelineStatus ? (pipelineStatus.pipeline_running ? (pipelineStatus.phase ?? 'RUNNING').toUpperCase() : 'IDLE') : '...'}
              sub={pipelineStatus?.pipeline_running
                ? `${pipelineStatus.phase}: ${pipelineStatus.ingest?.done ?? 0}/${pipelineStatus.ingest?.total ?? 0}`
                : 'ready'}
              ok={!pipelineStatus?.pipeline_running}
              running={pipelineStatus?.pipeline_running}
            />
            <StatusCard
              label="Symbols"
              value={String(usSymbols?.total_symbols ?? '...')}
              sub={`${usSymbols?.total_etfs ?? 0} sector ETFs`}
              ok={(usSymbols?.total_symbols ?? 0) > 100}
            />
            <StatusCard
              label="Setups Found"
              value={String(stats?.setupsFound ?? '...')}
              sub={`${stats?.strongSetups ?? 0} strong`}
              ok={(stats?.strongSetups ?? 0) > 0}
            />
            <StatusCard
              label="Avg Probability"
              value={stats ? `${stats.avgProbability.toFixed(1)}%` : '...'}
              sub="P(+5% in 5d)"
              ok={(stats?.avgProbability ?? 0) > 25}
            />
          </div>

          {/* Pipeline progress bars */}
          {pipelineStatus?.pipeline_running && pipelineStatus.ingest && (
            <div className="space-y-1">
              <div className="flex justify-between text-[10px] font-mono text-slate-500">
                <span>Ingest: {pipelineStatus.ingest.done}/{pipelineStatus.ingest.total}{pipelineStatus.ingest.current ? ` - fetching ${pipelineStatus.ingest.current}` : ''}</span>
                <span>{pipelineStatus.ingest.total > 0 ? Math.round((pipelineStatus.ingest.done / pipelineStatus.ingest.total) * 100) : 0}%</span>
              </div>
              <div className="h-1 w-full rounded-full bg-slate-800">
                <div className="h-1 rounded-full bg-sky-500 transition-all duration-500"
                  style={{ width: `${pipelineStatus.ingest.total > 0 ? Math.round((pipelineStatus.ingest.done / pipelineStatus.ingest.total) * 100) : 0}%` }} />
              </div>
            </div>
          )}
          {pipelineStatus?.pipeline_running && pipelineStatus.compute && (pipelineStatus.compute as any)?.total > 0 && (
            <div className="space-y-1">
              <div className="flex justify-between text-[10px] font-mono text-slate-500">
                <span>Compute: {(pipelineStatus.compute as any).done}/{(pipelineStatus.compute as any).total} symbols</span>
                <span>{Math.round(((pipelineStatus.compute as any).done / (pipelineStatus.compute as any).total) * 100)}%</span>
              </div>
              <div className="h-1 w-full rounded-full bg-slate-800">
                <div className="h-1 rounded-full bg-emerald-500 transition-all duration-500"
                  style={{ width: `${Math.round(((pipelineStatus.compute as any).done / (pipelineStatus.compute as any).total) * 100)}%` }} />
              </div>
            </div>
          )}

          <button
            onClick={() => pipelineRun.mutate()}
            disabled={pipelineRun.isPending || pipelineStatus?.pipeline_running}
            className={cn('flex items-center gap-2 rounded border px-4 py-2.5 text-xs font-mono font-semibold transition-colors',
              (pipelineRun.isPending || pipelineStatus?.pipeline_running)
                ? 'border-slate-700 text-slate-600 cursor-not-allowed'
                : 'border-sky-600/40 bg-sky-600/10 text-sky-400 hover:bg-sky-600/20'
            )}
          >
            <Database className={cn('h-4 w-4', pipelineStatus?.pipeline_running && 'animate-pulse')} />
            {pipelineStatus?.pipeline_running ? 'Pipeline Running...' : 'Run US Pipeline (Ingest + Compute)'}
          </button>
        </div>
      </Section>

      {/* ── Sector Indices Bar ──────────────────────────────────────────── */}
      <Section title="Sector ETF Indices" subtitle="S&P sector performance" defaultOpen>
        {indicesLoading ? (
          <div className="flex h-16 items-center justify-center text-slate-600 text-xs">Loading sector indices...</div>
        ) : sectorIndices?.indices && Object.keys(sectorIndices.indices).length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {Object.entries(sectorIndices.indices)
              .sort(([, a], [, b]) => (b.change_pct ?? 0) - (a.change_pct ?? 0))
              .map(([etf, data]) => {
                const pct = data.change_pct ?? 0;
                const isPositive = pct >= 0;
                return (
                  <div key={etf} className={cn(
                    'rounded border px-3 py-2 min-w-[130px]',
                    isPositive
                      ? 'border-emerald-500/20 bg-emerald-500/5'
                      : 'border-red-500/20 bg-red-500/5'
                  )}>
                    <div className="flex items-center justify-between gap-3">
                      <span className="text-xs font-mono font-bold text-slate-200">{etf}</span>
                      <span className={cn('text-xs font-mono font-bold', isPositive ? 'text-emerald-400' : 'text-red-400')}>
                        {isPositive ? '+' : ''}{pct.toFixed(2)}%
                      </span>
                    </div>
                    <div className="flex items-center justify-between mt-0.5">
                      <span className="text-[10px] font-mono text-slate-500 truncate max-w-[80px]">{data.sector_name}</span>
                      <span className="text-[10px] font-mono text-slate-400">${data.price?.toFixed(2)}</span>
                    </div>
                  </div>
                );
              })}
          </div>
        ) : (
          <div className="flex h-16 items-center justify-center text-slate-600 text-xs">No sector data. Run US Pipeline to fetch.</div>
        )}
      </Section>

      {/* ── Statistics Summary Cards ────────────────────────────────────── */}
      {stats && stats.totalAnalyzed > 0 && (
        <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Symbols Analyzed</p>
            <p className="text-xl font-mono font-bold text-slate-200 mt-1">{stats.totalAnalyzed}</p>
            <p className="text-[10px] font-mono text-slate-600">S&P 500 universe</p>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Setups Found</p>
            <p className="text-xl font-mono font-bold text-sky-400 mt-1">{stats.setupsFound}</p>
            <p className="text-[10px] font-mono text-slate-600">above threshold</p>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Strong Setups</p>
            <p className="text-xl font-mono font-bold text-emerald-400 mt-1">{stats.strongSetups}</p>
            <p className="text-[10px] font-mono text-slate-600">STRONG_SETUP rated</p>
          </div>
          <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
            <p className="text-[10px] font-mono text-slate-500 uppercase">Avg Probability</p>
            <p className="text-xl font-mono font-bold text-amber-400 mt-1">{stats.avgProbability.toFixed(1)}%</p>
            <p className="text-[10px] font-mono text-slate-600">P(+5% in 5 days)</p>
          </div>
        </div>
      )}

      {/* ── Top Predictions Table ───────────────────────────────────────── */}
      <Section title="Top Predictions" subtitle={`Sorted by probability descending${sortedSetups.length > 0 ? ` - ${sortedSetups.length} setups` : ''}`} defaultOpen>
        {predictLoading ? (
          <div className="flex h-24 items-center justify-center text-slate-600 text-xs">Analyzing US symbols...</div>
        ) : sortedSetups.length > 0 ? (
          <div className="overflow-x-auto max-h-[600px] overflow-y-auto">
            <table className="w-full text-[11px] font-mono">
              <thead className="sticky top-0 bg-slate-950">
                <tr className="border-b border-slate-800">
                  <th className="px-2 py-2 text-left text-[10px] text-slate-500 uppercase">Symbol</th>
                  <th className="px-2 py-2 text-left text-[10px] text-slate-500 uppercase">Sector</th>
                  <th className="px-2 py-2 text-right text-[10px] text-slate-500 uppercase">Close</th>
                  <th className="px-2 py-2 text-right text-[10px] text-slate-500 uppercase">Score</th>
                  <th className="px-2 py-2 text-right text-[10px] text-emerald-500 uppercase">P(+5%)</th>
                  <th className="px-2 py-2 text-right text-[10px] text-sky-500 uppercase">Edge</th>
                  <th className="px-2 py-2 text-center text-[10px] text-slate-500 uppercase">Confidence</th>
                  <th className="px-2 py-2 text-left text-[10px] text-slate-500 uppercase">Vol Regime</th>
                  <th className="px-2 py-2 text-right text-[10px] text-slate-500 uppercase">Setups</th>
                  <th className="px-2 py-2 text-left text-[10px] text-slate-500 uppercase">Strategy</th>
                  <th className="px-2 py-2 text-center text-[10px] text-slate-500 uppercase">Assessment</th>
                </tr>
              </thead>
              <tbody>
                {sortedSetups.map((s: any, i: number) => {
                  const assessment = s.assessment ?? '';
                  const rowBg =
                    assessment === 'STRONG_SETUP' ? 'bg-emerald-500/5' :
                    assessment === 'MODERATE' ? '' : '';
                  return (
                    <tr key={`${s.symbol}-${i}`} className={cn('border-b border-slate-800/40 hover:bg-slate-800/20', rowBg)}>
                      <td className="px-2 py-1.5 font-semibold text-slate-200">{s.symbol}</td>
                      <td className="px-2 py-1.5 text-slate-500 text-[10px]">{s.sector}</td>
                      <td className="px-2 py-1.5 text-right text-slate-300">${Number(s.close).toFixed(2)}</td>
                      <td className="px-2 py-1.5 text-right"><ScoreBadge value={Number(s.composite_score)} /></td>
                      <td className={cn('px-2 py-1.5 text-right font-bold', pctHitColor(s.probability_5pct_5d))}>
                        {Number(s.probability_5pct_5d).toFixed(1)}%
                      </td>
                      <td className={cn('px-2 py-1.5 text-right', (s.edge_over_baseline ?? 0) > 0 ? 'text-emerald-400' : 'text-slate-500')}>
                        {(s.edge_over_baseline ?? 0) > 0 ? '+' : ''}{Number(s.edge_over_baseline).toFixed(1)}%
                      </td>
                      <td className="px-2 py-1.5 text-center">
                        <span className={cn('inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-semibold',
                          s.confidence === 'high' ? 'border-emerald-500/40 bg-emerald-500/15 text-emerald-400' :
                          s.confidence === 'moderate' ? 'border-sky-500/40 bg-sky-500/15 text-sky-400' :
                          'border-slate-700 bg-slate-800 text-slate-500'
                        )}>
                          {s.confidence}
                        </span>
                      </td>
                      <td className="px-2 py-1.5 text-slate-400">{s.vol_regime}</td>
                      <td className="px-2 py-1.5 text-right text-slate-400">{s.matching_setups ?? '—'}</td>
                      <td className="px-2 py-1.5 text-slate-400 max-w-[140px] truncate">{s.strategy}</td>
                      <td className="px-2 py-1.5 text-center">
                        <span className={cn('inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-mono font-bold', assessmentStyle(assessment))}>
                          {assessment === 'STRONG_SETUP' ? 'STRONG' : assessment === 'MODERATE' ? 'MODERATE' : assessment || 'WEAK'}
                        </span>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : predictions?.status === 'no_data' ? (
          <div className="rounded border border-slate-800 bg-slate-900/50 p-6 text-center">
            <Database className="h-6 w-6 text-slate-600 mx-auto mb-2"/>
            <p className="text-xs font-mono text-slate-500">No US historical data yet.</p>
            <p className="text-xs font-mono text-slate-600 mt-1">Click &quot;Run US Pipeline&quot; to ingest S&amp;P 500 data from Yahoo Finance.</p>
          </div>
        ) : (
          <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No setups found above threshold.</div>
        )}
      </Section>

      {/* ── Agent Trade Status (Placeholder) ────────────────────────────── */}
      <Section title="Agent Trade Status" subtitle="US positional trading agent" defaultOpen>
        <div className="rounded border border-sky-500/20 bg-sky-500/5 p-4">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-3">
              <div className="flex items-center gap-2">
                <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399] animate-pulse" />
                <span className="text-xs font-mono font-bold text-slate-200">Positional Trading: Active</span>
              </div>
            </div>
            <span className="text-[10px] font-mono text-slate-600">US Market Agent</span>
          </div>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4 mt-4">
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Capital Allocated</p>
              <p className="text-sm font-mono font-bold text-slate-200 mt-0.5">$50,000</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Positions Open</p>
              <p className="text-sm font-mono font-bold text-slate-200 mt-0.5">0 / 10</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Realized P&L</p>
              <p className="text-sm font-mono font-bold text-slate-400 mt-0.5">$0.00</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Unrealized P&L</p>
              <p className="text-sm font-mono font-bold text-slate-400 mt-0.5">$0.00</p>
            </div>
          </div>
          <p className="text-[10px] font-mono text-slate-600 mt-3">
            Agent will auto-enter positions based on STRONG_SETUP predictions with high confidence.
            Risk management: max 5% per position, 2% portfolio stop-loss.
          </p>
        </div>
      </Section>

      {/* ── Universe by Sector ──────────────────────────────────────────── */}
      {usSymbols?.sectors && (
        <Section title="Universe by Sector" subtitle={`${usSymbols.total_symbols} equities across ${Object.keys(usSymbols.sectors).length} sectors`} defaultOpen={false}>
          <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-2">
            {Object.entries(usSymbols.sectors)
              .sort(([, a], [, b]) => b.count - a.count)
              .map(([sector, data]) => (
              <div key={sector} className="rounded border border-slate-800 bg-slate-900/50 p-2.5">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-mono font-bold text-slate-300">{sector}</span>
                  <span className="text-[10px] font-mono text-slate-500">{data.count} stocks</span>
                </div>
                <div className="text-[10px] font-mono text-slate-600 mt-1 truncate">
                  {data.symbols.slice(0, 6).join(', ')}{data.symbols.length > 6 ? '...' : ''}
                </div>
              </div>
            ))}
          </div>
        </Section>
      )}
    </div>
  );
}

// ══════════════════════════════════════════════════════════════════════════════
// Root page with market selector + tab switcher
// ══════════════════════════════════════════════════════════════════════════════

type MarketId = 'nse' | 'us';

const NSE_TABS = [
  { id: 'live',       label: 'Live Research',       icon: Activity },
  { id: 'historical', label: 'Historical Analysis',  icon: History },
] as const;

const US_TABS = [
  { id: 'us-live',    label: 'Market Overview',     icon: Activity },
] as const;

type NseTabId = typeof NSE_TABS[number]['id'];
type UsTabId  = typeof US_TABS[number]['id'];

export default function FnOResearchPage() {
  const [market, setMarket] = useState<MarketId>('nse');
  const [nseTab, setNseTab] = useState<NseTabId>('live');
  const [usTab, setUsTab]   = useState<UsTabId>('us-live');
  const { data: overview } = useFnOOverview();

  return (
    <div className="min-h-screen bg-[#020617] text-slate-200">
      {/* Header */}
      <div className="sticky top-0 z-30 border-b border-slate-800 bg-[#020617]/95 backdrop-blur px-6 py-3">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <BarChart3 className="h-4 w-4 text-emerald-500"/>
            <span className="font-mono text-sm font-bold text-slate-100">FnO Research</span>
            <span className="text-xs text-slate-600 font-mono">Multi-Market Quantitative Engine</span>
          </div>
          {market === 'nse' && overview?.bar_clock?.is_market_hours && (
            <div className="hidden lg:flex items-center gap-4">
              <BarClock clock={overview.bar_clock.bar_30m} label="30m"/>
              <BarClock clock={overview.bar_clock.bar_60m} label="60m"/>
            </div>
          )}
        </div>

        {/* Market selector */}
        <div className="flex items-center gap-2 mt-3">
          <div className="flex items-center rounded-lg border border-slate-700 bg-slate-900/60 p-0.5">
            <button
              onClick={() => setMarket('nse')}
              className={cn(
                'flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-xs font-mono font-semibold transition-all',
                market === 'nse'
                  ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30 shadow-sm'
                  : 'text-slate-500 hover:text-slate-300 border border-transparent'
              )}
            >
              <span className="text-sm">&#x1F1EE;&#x1F1F3;</span> NSE
            </button>
            <button
              onClick={() => setMarket('us')}
              className={cn(
                'flex items-center gap-1.5 rounded-md px-3.5 py-1.5 text-xs font-mono font-semibold transition-all',
                market === 'us'
                  ? 'bg-sky-500/15 text-sky-400 border border-sky-500/30 shadow-sm'
                  : 'text-slate-500 hover:text-slate-300 border border-transparent'
              )}
            >
              <span className="text-sm">&#x1F1FA;&#x1F1F8;</span> US
            </button>
          </div>

          {/* Divider */}
          <div className="h-5 w-px bg-slate-700 mx-1" />

          {/* Sub-tabs based on market */}
          {market === 'nse' ? (
            <div className="flex items-center gap-1">
              {NSE_TABS.map(tab => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.id}
                    onClick={() => setNseTab(tab.id)}
                    className={cn(
                      'flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-mono font-medium transition-colors',
                      nseTab === tab.id
                        ? 'bg-slate-800 text-emerald-400'
                        : 'text-slate-500 hover:bg-slate-900 hover:text-slate-300'
                    )}
                  >
                    <Icon className="h-3 w-3"/>
                    {tab.label}
                  </button>
                );
              })}
            </div>
          ) : (
            <div className="flex items-center gap-1">
              {US_TABS.map(tab => {
                const Icon = tab.icon;
                return (
                  <button
                    key={tab.id}
                    onClick={() => setUsTab(tab.id)}
                    className={cn(
                      'flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-mono font-medium transition-colors',
                      usTab === tab.id
                        ? 'bg-slate-800 text-sky-400'
                        : 'text-slate-500 hover:bg-slate-900 hover:text-slate-300'
                    )}
                  >
                    <Icon className="h-3 w-3"/>
                    {tab.label}
                  </button>
                );
              })}
              <span className="text-[10px] font-mono text-slate-600 ml-2">S&amp;P 500 · Yahoo Finance</span>
            </div>
          )}
        </div>
      </div>

      <div className="px-6 py-5">
        {market === 'nse' && nseTab === 'live'       && <LiveTab />}
        {market === 'nse' && nseTab === 'historical' && <HistoricalTab />}
        {market === 'us'  && usTab === 'us-live'     && <USMarketTab />}
      </div>
    </div>
  );
}
