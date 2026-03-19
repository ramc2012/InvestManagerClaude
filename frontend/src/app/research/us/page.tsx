'use client';

import { useState, useMemo } from 'react';
import {
  Database, Activity, BarChart3, Globe, TrendingUp,
  TrendingDown, ChevronRight, ChevronDown,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  useUSSectorIndices, useUSSymbols, useUSPipelineStatus,
  useUSPipelineRun, useUSPredict, useUSProbabilityTable,
  useUSVolRegime, useUSCalibration,
} from '@/hooks/use-fno-research';
import type { VolRegimeBucket, CalibrationRow } from '@/types/fno-research';

// ─── Helpers ──────────────────────────────────────────────────────────────────

function fmt(n: number | null | undefined, d = 2) {
  if (n == null || !isFinite(n)) return '\u2014';
  return n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtPct(n: number | null | undefined, sign = true) {
  if (n == null || !isFinite(n)) return '\u2014';
  const s = sign && n > 0 ? '+' : '';
  return `${s}${n.toFixed(2)}%`;
}
function pctHitColor(v: number) {
  return v >= 60 ? 'text-emerald-300 font-bold' : v >= 40 ? 'text-sky-400' : v >= 25 ? 'text-amber-400' : 'text-slate-500';
}
function retColor(v: number) {
  return v >= 5 ? 'text-emerald-300' : v >= 2 ? 'text-emerald-500' : v <= -5 ? 'text-red-300' : v <= -2 ? 'text-red-500' : 'text-slate-400';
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

function StatusCard({ label, value, sub, ok, running }: { label: string; value: string; sub?: string; ok?: boolean; running?: boolean }) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
      <p className="text-[10px] font-mono text-slate-500 uppercase">{label}</p>
      <p className={cn('text-sm font-mono font-bold mt-1', running ? 'text-amber-400 animate-pulse' : ok ? 'text-emerald-400' : 'text-slate-400')}>{value}</p>
      {sub && <p className="text-[10px] font-mono text-slate-600 mt-0.5 truncate">{sub}</p>}
    </div>
  );
}

// ── Assessment styling helper ─────────────────────────────────────────────

function assessmentStyle(assessment: string) {
  if (assessment === 'STRONG_SETUP') return 'text-emerald-400 bg-emerald-500/10 border-emerald-500/30';
  if (assessment === 'MODERATE')     return 'text-sky-400 bg-sky-500/10 border-sky-500/30';
  return 'text-slate-500 bg-slate-800 border-slate-700';
}

// ══════════════════════════════════════════════════════════════════════════════
// US Research Page
// ══════════════════════════════════════════════════════════════════════════════

export default function USResearchPage() {
  const { data: sectorIndices, isLoading: indicesLoading } = useUSSectorIndices();
  const { data: usSymbols } = useUSSymbols();
  const { data: pipelineStatus } = useUSPipelineStatus();
  const { data: predictions, isLoading: predictLoading } = useUSPredict(10, 50);
  const pipelineRun = useUSPipelineRun();
  const { data: volRegimeData } = useUSVolRegime();
  const { data: calibData } = useUSCalibration();

  const [probScoreField, setProbScoreField] = useState('composite_score');
  const [probDirection, setProbDirection] = useState<'bull' | 'bear'>('bull');
  const { data: probData } = useUSProbabilityTable(probScoreField, probDirection);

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

  return (
    <div className="min-h-screen bg-[#020617] text-slate-200">
      {/* Header */}
      <div className="sticky top-0 z-30 border-b border-slate-800 bg-[#020617]/95 backdrop-blur px-6 py-3">
        <div className="flex items-center justify-between gap-4">
          <div className="flex items-center gap-3">
            <Globe className="h-4 w-4 text-sky-500"/>
            <span className="font-mono text-sm font-bold text-slate-100">US Market Research</span>
            <span className="text-xs text-slate-600 font-mono">S&amp;P 500 Quantitative Engine</span>
          </div>
          <div className="flex items-center gap-3">
            {pipelineStatus?.pipeline_running && (
              <span className="text-xs font-mono text-amber-400 animate-pulse">
                Pipeline: {pipelineStatus.phase}
              </span>
            )}
            <button
              onClick={() => pipelineRun.mutate()}
              disabled={pipelineRun.isPending || pipelineStatus?.pipeline_running}
              className={cn('flex items-center gap-2 rounded border px-3 py-1.5 text-xs font-mono font-semibold transition-colors',
                (pipelineRun.isPending || pipelineStatus?.pipeline_running)
                  ? 'border-slate-700 text-slate-600 cursor-not-allowed'
                  : 'border-sky-600/40 bg-sky-600/10 text-sky-400 hover:bg-sky-600/20'
              )}
            >
              <Database className={cn('h-3.5 w-3.5', pipelineStatus?.pipeline_running && 'animate-pulse')} />
              {pipelineStatus?.pipeline_running ? 'Running...' : 'Run Pipeline'}
            </button>
          </div>
        </div>
      </div>

      <div className="px-6 py-5 space-y-4">

        {/* ── Sector ETF Bar ───────────────────────────────────────────── */}
        <Section title="Sector ETF Performance" subtitle="Real-time sector rotation" defaultOpen>
          {indicesLoading ? (
            <div className="flex h-16 items-center justify-center text-slate-600 text-xs">Loading...</div>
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
            <div className="flex h-16 items-center justify-center text-slate-600 text-xs">No sector data. Run pipeline to fetch.</div>
          )}
        </Section>

        {/* ── Pipeline Status ────────────────────────────────────────────── */}
        <Section title="Pipeline Status" subtitle="Data ingest + feature computation" defaultOpen>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatusCard
              label="Pipeline"
              value={pipelineStatus ? (pipelineStatus.pipeline_running ? (pipelineStatus.phase ?? 'RUNNING').toUpperCase() : 'IDLE') : '...'}
              sub={pipelineStatus?.pipeline_running
                ? `${pipelineStatus.ingest?.done ?? 0}/${pipelineStatus.ingest?.total ?? 0}`
                : 'ready'}
              ok={!pipelineStatus?.pipeline_running}
              running={pipelineStatus?.pipeline_running}
            />
            <StatusCard
              label="Universe"
              value={String(usSymbols?.total_symbols ?? '...')}
              sub={`${usSymbols?.total_etfs ?? 0} ETFs`}
              ok={(usSymbols?.total_symbols ?? 0) > 100}
            />
            <StatusCard
              label="Setups"
              value={String(stats?.setupsFound ?? '...')}
              sub={`${stats?.strongSetups ?? 0} strong`}
              ok={(stats?.strongSetups ?? 0) > 0}
            />
            <StatusCard
              label="Avg P(+5%)"
              value={stats ? `${stats.avgProbability.toFixed(1)}%` : '...'}
              sub="5-day window"
              ok={(stats?.avgProbability ?? 0) > 25}
            />
          </div>
          {pipelineStatus?.pipeline_running && pipelineStatus.ingest && (
            <div className="space-y-1 mt-3">
              <div className="flex justify-between text-[10px] font-mono text-slate-500">
                <span>Ingest: {pipelineStatus.ingest.done}/{pipelineStatus.ingest.total}</span>
                <span>{pipelineStatus.ingest.total > 0 ? Math.round((pipelineStatus.ingest.done / pipelineStatus.ingest.total) * 100) : 0}%</span>
              </div>
              <div className="h-1 w-full rounded-full bg-slate-800">
                <div className="h-1 rounded-full bg-sky-500 transition-all duration-500"
                  style={{ width: `${pipelineStatus.ingest.total > 0 ? Math.round((pipelineStatus.ingest.done / pipelineStatus.ingest.total) * 100) : 0}%` }} />
              </div>
            </div>
          )}
        </Section>

        {/* ── Statistics Cards ───────────────────────────────────────────── */}
        {stats && stats.totalAnalyzed > 0 && (
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Symbols Analyzed</p>
              <p className="text-xl font-mono font-bold text-slate-200 mt-1">{stats.totalAnalyzed}</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Setups Found</p>
              <p className="text-xl font-mono font-bold text-sky-400 mt-1">{stats.setupsFound}</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Strong Setups</p>
              <p className="text-xl font-mono font-bold text-emerald-400 mt-1">{stats.strongSetups}</p>
            </div>
            <div className="rounded border border-slate-800 bg-slate-900/40 p-3">
              <p className="text-[10px] font-mono text-slate-500 uppercase">Avg Probability</p>
              <p className="text-xl font-mono font-bold text-amber-400 mt-1">{stats.avgProbability.toFixed(1)}%</p>
            </div>
          </div>
        )}

        {/* ── Predictions Table ──────────────────────────────────────────── */}
        <Section title="Top Predictions" subtitle={`${sortedSetups.length} setups sorted by probability`} defaultOpen>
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
                    const rowBg = assessment === 'STRONG_SETUP' ? 'bg-emerald-500/5' : '';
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
                        <td className="px-2 py-1.5 text-right text-slate-400">{s.matching_setups ?? '\u2014'}</td>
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
              <p className="text-xs font-mono text-slate-600 mt-1">Click &quot;Run Pipeline&quot; to ingest S&amp;P 500 data.</p>
            </div>
          ) : (
            <div className="flex h-24 items-center justify-center text-slate-600 text-xs">No setups found.</div>
          )}
        </Section>

        {/* ── US Probability Table ──────────────────────────────────────── */}
        <Section title="Score Bucket Probability (US)" subtitle="Historical probability by score range" defaultOpen={false}>
          <div className="space-y-3">
            <div className="flex flex-wrap gap-3 items-center">
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-mono text-slate-500 uppercase">Score</span>
                {(['composite_score'] as const).map(f => (
                  <button key={f} onClick={() => setProbScoreField(f)}
                    className={cn('rounded border px-2 py-0.5 text-[11px] font-mono transition-colors',
                      probScoreField === f ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-slate-700 text-slate-500'
                    )}>
                    Composite
                  </button>
                ))}
              </div>
              <div className="flex items-center gap-2">
                <span className="text-[10px] font-mono text-slate-500 uppercase">Direction</span>
                {(['bull', 'bear'] as const).map(d => (
                  <button key={d} onClick={() => setProbDirection(d)}
                    className={cn('rounded border px-2 py-0.5 text-[11px] font-mono transition-colors',
                      probDirection === d ? 'border-sky-500/40 bg-sky-500/15 text-sky-300' : 'border-slate-700 text-slate-500'
                    )}>
                    {d}
                  </button>
                ))}
              </div>
            </div>
            {probData?.rows?.length ? (
              <div className="overflow-x-auto">
                <table className="w-full text-xs font-mono">
                  <thead>
                    <tr className="border-b border-slate-800">
                      <th className="px-3 py-2 text-left text-[10px] text-slate-500 uppercase">Score Bucket</th>
                      <th className="px-3 py-2 text-right text-[10px] text-slate-500 uppercase">N</th>
                      <th className="px-3 py-2 text-right text-[10px] text-emerald-600 uppercase">+3%/3d</th>
                      <th className="px-3 py-2 text-right text-[10px] text-emerald-500 uppercase">+5%/5d</th>
                      <th className="px-3 py-2 text-right text-[10px] text-sky-500 uppercase">+10%/10d</th>
                      <th className="px-3 py-2 text-right text-[10px] text-slate-500 uppercase">Avg 5d Ret</th>
                    </tr>
                  </thead>
                  <tbody>
                    {probData.rows.map(r => (
                      <tr key={r.score_bucket} className={cn('border-b border-slate-800/50 hover:bg-slate-800/20', r.score_bucket >= 70 && 'bg-emerald-500/5')}>
                        <td className="px-3 py-2 font-bold">
                          <span className={cn(r.score_bucket >= 70 ? 'text-emerald-400' : r.score_bucket >= 50 ? 'text-sky-400' : 'text-slate-500')}>
                            {r.score_bucket}&ndash;{r.score_bucket + 10}
                          </span>
                        </td>
                        <td className="px-3 py-2 text-right text-slate-400">{r.n.toLocaleString()}</td>
                        <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_3))}>{r.pct_3}%</td>
                        <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_5))}>{r.pct_5}%</td>
                        <td className={cn('px-3 py-2 text-right', pctHitColor(r.pct_10))}>{r.pct_10}%</td>
                        <td className={cn('px-3 py-2 text-right', retColor(r.avg_ret_5d))}>{fmtPct(r.avg_ret_5d)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <div className="flex h-16 items-center justify-center text-slate-600 text-xs">No data. Run US pipeline first.</div>
            )}
          </div>
        </Section>

        {/* ── Vol Regime Distribution ───────────────────────────────────── */}
        {volRegimeData?.buckets && volRegimeData.buckets.length > 0 && (
          <Section title="Vol Regime Distribution (US)" subtitle="HV20/HV60 ratio across S&P 500" defaultOpen={false}>
            <div className="grid grid-cols-5 gap-3">
              {volRegimeData.buckets.map((b: VolRegimeBucket) => {
                const isContraction = b.bucket.startsWith('<') || b.bucket === '0.7-0.9';
                const isExpansion = b.bucket === '1.1-1.3' || b.bucket.startsWith('>');
                return (
                  <div key={b.bucket} className="text-center space-y-1.5">
                    <p className={cn('text-[11px] font-mono font-bold',
                      isContraction ? 'text-emerald-400' : isExpansion ? 'text-amber-400' : 'text-slate-400'
                    )}>{b.bucket}</p>
                    <p className="text-xs font-mono text-slate-300 font-bold">{b.count.toLocaleString()}</p>
                    <p className="text-[10px] font-mono text-slate-500">{b.pct_of_universe.toFixed(1)}%</p>
                    <div className="rounded border border-slate-800 bg-slate-900/60 px-2 py-1">
                      <p className={cn('text-[11px] font-mono font-bold', retColor(b.avg_ret_5d))}>
                        {b.avg_ret_5d > 0 ? '+' : ''}{b.avg_ret_5d.toFixed(2)}%
                      </p>
                      <p className="text-[9px] font-mono text-slate-600">avg 5d</p>
                    </div>
                  </div>
                );
              })}
            </div>
            {volRegimeData.interpretation && (
              <p className="text-[10px] font-mono text-slate-600 mt-3 leading-relaxed">{volRegimeData.interpretation}</p>
            )}
          </Section>
        )}

        {/* ── Weight Calibration ────────────────────────────────────────── */}
        {calibData?.rows && calibData.rows.length > 0 && (
          <Section title="Factor Calibration (US)" subtitle="Correlation with 5-day forward return" defaultOpen={false}>
            <div className="overflow-x-auto">
              <table className="w-full text-xs font-mono">
                <thead>
                  <tr className="border-b border-slate-800">
                    <th className="px-3 py-2 text-left text-[10px] text-slate-500">Factor</th>
                    <th className="px-3 py-2 text-right text-[10px] text-slate-500">Correlation</th>
                    <th className="px-3 py-2 text-right text-[10px] text-slate-500">Global Mean</th>
                    <th className="px-3 py-2 text-right text-[10px] text-emerald-600">Mean on +5%</th>
                    <th className="px-3 py-2 text-right text-[10px] text-red-600">Mean on -5%</th>
                  </tr>
                </thead>
                <tbody>
                  {calibData.rows.map((r: CalibrationRow) => (
                    <tr key={r.factor} className="border-b border-slate-800/50 hover:bg-slate-800/20">
                      <td className="px-3 py-2 font-semibold text-slate-300">{r.factor}</td>
                      <td className={cn('px-3 py-2 text-right font-bold', r.corr_ret5d >= 0 ? 'text-emerald-400' : 'text-red-400')}>
                        {r.corr_ret5d.toFixed(4)}
                      </td>
                      <td className="px-3 py-2 text-right text-slate-400">{fmt(r.global_mean)}</td>
                      <td className="px-3 py-2 text-right text-emerald-500">{fmt(r.mean_on_5pct_bull)}</td>
                      <td className="px-3 py-2 text-right text-red-500">{fmt(r.mean_on_5pct_bear)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Section>
        )}

        {/* ── Agent Trade Status ─────────────────────────────────────────── */}
        <Section title="Agent Trade Status" subtitle="US positional trading agent" defaultOpen>
          <div className="rounded border border-sky-500/20 bg-sky-500/5 p-4">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-400 shadow-[0_0_8px_#34d399] animate-pulse" />
                <span className="text-xs font-mono font-bold text-slate-200">Positional Trading: Active</span>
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
                <p className="text-[10px] font-mono text-slate-500 uppercase">Realized P&amp;L</p>
                <p className="text-sm font-mono font-bold text-slate-400 mt-0.5">$0.00</p>
              </div>
              <div className="rounded border border-slate-800 bg-slate-900/60 p-2.5">
                <p className="text-[10px] font-mono text-slate-500 uppercase">Unrealized P&amp;L</p>
                <p className="text-sm font-mono font-bold text-slate-400 mt-0.5">$0.00</p>
              </div>
            </div>
            <p className="text-[10px] font-mono text-slate-600 mt-3">
              Agent auto-enters positions on STRONG_SETUP with high confidence. Max 5% per position, 2% portfolio stop-loss.
            </p>
          </div>
        </Section>

        {/* ── Universe Sectors ───────────────────────────────────────────── */}
        {usSymbols?.sectors && (
          <Section title="Universe by Sector" subtitle={`${usSymbols.total_symbols} equities`} defaultOpen={false}>
            <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-2">
              {Object.entries(usSymbols.sectors)
                .sort(([, a], [, b]) => b.count - a.count)
                .map(([sector, data]) => (
                <div key={sector} className="rounded border border-slate-800 bg-slate-900/50 p-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-mono font-bold text-slate-300">{sector}</span>
                    <span className="text-[10px] font-mono text-slate-500">{data.count}</span>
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
    </div>
  );
}
