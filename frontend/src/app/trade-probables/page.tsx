'use client';

import { useState, useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import {
  TrendingUp,
  TrendingDown,
  RefreshCw,
  Target,
  ShieldAlert,
  BarChart2,
  CalendarDays,
  Calendar,
  Zap,
  SlidersHorizontal,
  ArrowUpRight,
  ArrowDownRight,
} from 'lucide-react';
import { apiFetch } from '@/lib/api';
import { cn } from '@/lib/utils';

// ─── Types ─────────────────────────────────────────────────────────────────────

interface Probable {
  symbol: string;
  display_name: string;
  ltp: number;
  direction: 'bullish' | 'bearish';
  probability: number;
  expected_move_pct: number;
  target: number;
  target_pct: number;
  stop: number;
  stop_pct: number;
  rr: number | null;
  rsi: number | null;
  roc: number | null;
  atr: number;
  atr_pct: number;
  setup: string;
  pct_from_high: number;
  pct_from_low: number;
  high_52w: number;
  low_52w: number;
  candle_count: number;
}

interface ScanResult {
  results: Probable[];
  horizon: string;
  total: number;
  bullish_count: number;
  bearish_count: number;
  avg_expected_move_pct: number;
  avg_rr: number;
  threshold_pct: number;
  symbols_scanned: number;
  note?: string;
}

// ─── Formatters ────────────────────────────────────────────────────────────────

function fmt(n: number | null | undefined, digits = 2) {
  if (n == null || !isFinite(n)) return '—';
  return n.toLocaleString('en-IN', { minimumFractionDigits: digits, maximumFractionDigits: digits });
}
function fmtPct(n: number | null | undefined, showSign = true) {
  if (n == null || !isFinite(n)) return '—';
  const sign = showSign && n > 0 ? '+' : '';
  return `${sign}${n.toFixed(2)}%`;
}

// ─── Probability badge ─────────────────────────────────────────────────────────

function ProbBadge({ value }: { value: number }) {
  const color =
    value >= 80 ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40' :
    value >= 65 ? 'bg-sky-500/20 text-sky-300 border-sky-500/40' :
    value >= 50 ? 'bg-amber-500/20 text-amber-300 border-amber-500/40' :
                  'bg-slate-700 text-slate-400 border-slate-600';
  return (
    <span className={cn('rounded border px-2 py-0.5 text-xs font-bold tabular-nums', color)}>
      {value}%
    </span>
  );
}

// ─── Direction badge ────────────────────────────────────────────────────────────

function DirBadge({ dir }: { dir: 'bullish' | 'bearish' }) {
  return (
    <span
      className={cn(
        'flex items-center gap-1 rounded border px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide',
        dir === 'bullish'
          ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
          : 'border-red-500/40 bg-red-500/10 text-red-300',
      )}
    >
      {dir === 'bullish'
        ? <ArrowUpRight className="h-3 w-3" />
        : <ArrowDownRight className="h-3 w-3" />}
      {dir}
    </span>
  );
}

// ─── Probability bar ───────────────────────────────────────────────────────────

function ProbBar({ value }: { value: number }) {
  const pct = Math.min(100, Math.max(0, value));
  const color = pct >= 80 ? 'bg-emerald-500' : pct >= 65 ? 'bg-sky-500' : pct >= 50 ? 'bg-amber-500' : 'bg-slate-600';
  return (
    <div className="flex items-center gap-1.5">
      <div className="flex-1 h-1.5 rounded-full bg-slate-800">
        <div className={cn('h-1.5 rounded-full', color)} style={{ width: `${pct}%` }} />
      </div>
      <span className="w-8 text-right text-[10px] tabular-nums text-slate-400">{pct}%</span>
    </div>
  );
}

// ─── Stat card ─────────────────────────────────────────────────────────────────

function StatCard({
  label,
  value,
  sub,
  icon: Icon,
  tone = 'default',
}: {
  label: string;
  value: string | number;
  sub?: string;
  icon: React.ElementType;
  tone?: 'bullish' | 'bearish' | 'default';
}) {
  const iconColor =
    tone === 'bullish' ? 'text-emerald-400' :
    tone === 'bearish' ? 'text-red-400' :
    'text-slate-400';
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-4">
      <div className={cn('flex items-center gap-2', iconColor)}>
        <Icon className="h-4 w-4" />
        <span className="text-[10px] font-semibold uppercase tracking-[0.2em] text-slate-500">{label}</span>
      </div>
      <div className="mt-2 text-2xl font-bold text-slate-100 tabular-nums">{value}</div>
      {sub && <div className="mt-0.5 text-xs text-slate-500">{sub}</div>}
    </div>
  );
}

// ─── Main page ─────────────────────────────────────────────────────────────────

export default function TradeProbablesPage() {
  const [horizon, setHorizon] = useState<'weekly' | 'monthly'>('weekly');
  const [dirFilter, setDirFilter] = useState<'all' | 'bullish' | 'bearish'>('all');
  const [minProb, setMinProb] = useState(50);
  const [sortBy, setSortBy] = useState<'probability' | 'expected_move_pct' | 'rr' | 'roc'>('probability');

  const { data, isLoading, isFetching, refetch, error } = useQuery<ScanResult>({
    queryKey: ['trade-probables', horizon, dirFilter, minProb],
    queryFn: () =>
      apiFetch<ScanResult>(
        `/trade-probables/scan?horizon=${horizon}&direction=${dirFilter}&min_probability=${minProb}`,
      ),
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  });

  const sorted = useMemo(() => {
    if (!data?.results) return [];
    return [...data.results].sort((a, b) => {
      if (sortBy === 'probability') return b.probability - a.probability;
      if (sortBy === 'expected_move_pct') return b.expected_move_pct - a.expected_move_pct;
      if (sortBy === 'rr') return (b.rr ?? 0) - (a.rr ?? 0);
      if (sortBy === 'roc') return Math.abs(b.roc ?? 0) - Math.abs(a.roc ?? 0);
      return 0;
    });
  }, [data?.results, sortBy]);

  const thresholdLabel = horizon === 'weekly' ? '>3–5% in 5 days' : '>10% in 20 days';

  return (
    <div className="space-y-5">
      {/* ── Header ─────────────────────────────────────────────────────── */}
      <section className="rounded-xl border border-slate-800 bg-slate-900/70 p-5">
        <div className="flex flex-wrap items-start justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 text-sky-300">
              <Zap className="h-4 w-4" />
              <span className="text-[10px] font-semibold uppercase tracking-[0.24em]">Trade Probables</span>
            </div>
            <h1 className="mt-2 text-xl font-semibold text-slate-100">
              Swing Trade Probability Scanner
            </h1>
            <p className="mt-1.5 text-sm text-slate-400">
              ATR-based probability ranking for Nifty 50 stocks. Weekly scan identifies
              {' '}<span className="text-amber-300 font-medium">3–5% movers</span> in 5 days;
              monthly scan identifies
              {' '}<span className="text-emerald-300 font-medium">10%+ movers</span> in 20 days.
              Scored on momentum, RSI, trend and volatility.
            </p>
          </div>
          <button
            onClick={() => refetch()}
            disabled={isFetching}
            className="flex items-center gap-2 rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:border-slate-600 hover:text-slate-100 disabled:opacity-50 transition-colors"
          >
            <RefreshCw className={cn('h-4 w-4', isFetching && 'animate-spin')} />
            {isFetching ? 'Scanning…' : 'Refresh'}
          </button>
        </div>

        {/* Controls */}
        <div className="mt-5 flex flex-wrap items-center gap-3">
          {/* Horizon tabs */}
          <div className="flex rounded-lg border border-slate-700 overflow-hidden">
            {(['weekly', 'monthly'] as const).map((h) => (
              <button
                key={h}
                onClick={() => setHorizon(h)}
                className={cn(
                  'flex items-center gap-1.5 px-4 py-1.5 text-xs font-semibold transition-colors',
                  horizon === h
                    ? 'bg-sky-600 text-white'
                    : 'bg-slate-900 text-slate-400 hover:text-slate-200',
                )}
              >
                {h === 'weekly'
                  ? <><CalendarDays className="h-3.5 w-3.5" /> Weekly</>
                  : <><Calendar className="h-3.5 w-3.5" /> Monthly</>
                }
              </button>
            ))}
          </div>

          {/* Direction filter */}
          <div className="flex rounded-lg border border-slate-700 overflow-hidden text-xs font-semibold">
            {(['all', 'bullish', 'bearish'] as const).map((d) => (
              <button
                key={d}
                onClick={() => setDirFilter(d)}
                className={cn(
                  'px-3 py-1.5 transition-colors',
                  dirFilter === d
                    ? d === 'bullish' ? 'bg-emerald-600 text-white'
                      : d === 'bearish' ? 'bg-red-600 text-white'
                      : 'bg-slate-700 text-slate-100'
                    : 'bg-slate-900 text-slate-400 hover:text-slate-200',
                )}
              >
                {d.charAt(0).toUpperCase() + d.slice(1)}
              </button>
            ))}
          </div>

          {/* Min probability */}
          <label className="flex items-center gap-2 text-xs text-slate-400">
            <SlidersHorizontal className="h-3.5 w-3.5" />
            Min Prob:
            <select
              value={minProb}
              onChange={(e) => setMinProb(Number(e.target.value))}
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200 outline-none"
            >
              {[40, 50, 55, 60, 65, 70, 75, 80].map((v) => (
                <option key={v} value={v}>{v}%</option>
              ))}
            </select>
          </label>

          {/* Sort */}
          <label className="flex items-center gap-2 text-xs text-slate-400">
            <BarChart2 className="h-3.5 w-3.5" />
            Sort:
            <select
              value={sortBy}
              onChange={(e) => setSortBy(e.target.value as typeof sortBy)}
              className="rounded border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-slate-200 outline-none"
            >
              <option value="probability">Probability</option>
              <option value="expected_move_pct">Expected Move</option>
              <option value="rr">Risk:Reward</option>
              <option value="roc">Momentum (ROC)</option>
            </select>
          </label>

          <span className="text-xs text-slate-600 border border-slate-800 rounded px-2 py-1">
            {thresholdLabel}
          </span>
        </div>
      </section>

      {/* ── Loading / error ─────────────────────────────────────────────── */}
      {isLoading && (
        <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-10 text-center text-sm text-slate-500">
          <RefreshCw className="mx-auto h-6 w-6 animate-spin mb-3 text-slate-600" />
          Fetching historical data for {horizon} scan…
        </div>
      )}

      {error && (
        <div className="rounded-xl border border-red-900/50 bg-red-950/20 p-4 text-sm text-red-300">
          {error instanceof Error ? error.message : 'Failed to load trade probables.'}
        </div>
      )}

      {data?.note && (
        <div className="rounded-xl border border-amber-900/50 bg-amber-950/20 p-4 text-sm text-amber-300">
          {data.note}
        </div>
      )}

      {/* ── Summary cards ────────────────────────────────────────────────── */}
      {data && !isLoading && (
        <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          <StatCard
            label="Total Probables"
            value={data.total}
            sub={`of ${data.symbols_scanned} symbols scanned`}
            icon={Zap}
          />
          <StatCard
            label="Bullish"
            value={data.bullish_count}
            sub={`expecting >${data.threshold_pct}% up`}
            icon={TrendingUp}
            tone="bullish"
          />
          <StatCard
            label="Bearish"
            value={data.bearish_count}
            sub={`expecting >${data.threshold_pct}% down`}
            icon={TrendingDown}
            tone="bearish"
          />
          <StatCard
            label="Avg Expected Move"
            value={`${data.avg_expected_move_pct}%`}
            sub={`avg R:R ${data.avg_rr}x`}
            icon={Target}
          />
        </section>
      )}

      {/* ── Results table ─────────────────────────────────────────────────── */}
      {data && !isLoading && sorted.length === 0 && (
        <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-10 text-center text-sm text-slate-500">
          No stocks meet the {thresholdLabel} criteria at ≥{minProb}% confidence.
          <br />
          <span className="text-xs text-slate-600">Lower the minimum probability or check again when market opens.</span>
        </div>
      )}

      {sorted.length > 0 && (
        <section className="rounded-xl border border-slate-800 bg-slate-900/70 overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-200">
              {sorted.length} Probable{sorted.length !== 1 ? 's' : ''} — {horizon === 'weekly' ? 'Weekly' : 'Monthly'} Horizon
            </h2>
            <span className="text-xs text-slate-500">Sorted by {sortBy.replace('_', ' ')}</span>
          </div>

          <div className="overflow-x-auto">
            <table className="min-w-full text-left text-xs">
              <thead>
                <tr className="border-b border-slate-800 text-[10px] uppercase tracking-[0.18em] text-slate-500">
                  <th className="px-4 py-2.5 font-medium">Symbol</th>
                  <th className="px-3 py-2.5 font-medium">Direction</th>
                  <th className="px-3 py-2.5 font-medium">Probability</th>
                  <th className="px-3 py-2.5 font-medium">LTP</th>
                  <th className="px-3 py-2.5 font-medium">Target</th>
                  <th className="px-3 py-2.5 font-medium">Stop</th>
                  <th className="px-3 py-2.5 font-medium">Exp Move</th>
                  <th className="px-3 py-2.5 font-medium">R:R</th>
                  <th className="px-3 py-2.5 font-medium">RSI</th>
                  <th className="px-3 py-2.5 font-medium">ROC</th>
                  <th className="px-3 py-2.5 font-medium">ATR%</th>
                  <th className="px-3 py-2.5 font-medium">52W Pos</th>
                  <th className="px-3 py-2.5 font-medium">Setup</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-900/80">
                {sorted.map((r) => {
                  const isBull = r.direction === 'bullish';
                  const rsiColor =
                    r.rsi == null ? 'text-slate-500' :
                    r.rsi > 70 ? 'text-amber-400' :
                    r.rsi < 30 ? 'text-purple-400' :
                    r.rsi > 55 ? 'text-emerald-400' :
                    r.rsi < 45 ? 'text-red-400' :
                    'text-slate-300';

                  // Position within 52W range (0 = at low, 100 = at high)
                  const range52 = r.high_52w - r.low_52w;
                  const pos52 = range52 > 0 ? Math.round((r.ltp - r.low_52w) / range52 * 100) : 50;

                  return (
                    <tr key={r.symbol} className="hover:bg-slate-800/30 transition-colors">
                      <td className="px-4 py-3">
                        <div className="font-semibold text-slate-200">{r.display_name}</div>
                        <div className="text-[10px] text-slate-600 mt-0.5">{r.candle_count}d data</div>
                      </td>

                      <td className="px-3 py-3">
                        <DirBadge dir={r.direction} />
                      </td>

                      <td className="px-3 py-3 w-32">
                        <div className="mb-1">
                          <ProbBadge value={r.probability} />
                        </div>
                        <ProbBar value={r.probability} />
                      </td>

                      <td className="px-3 py-3 font-mono text-slate-200">
                        {fmt(r.ltp)}
                      </td>

                      <td className="px-3 py-3">
                        <div className={cn('font-mono font-semibold', isBull ? 'text-emerald-300' : 'text-red-300')}>
                          {fmt(r.target)}
                        </div>
                        <div className={cn('text-[10px] mt-0.5', isBull ? 'text-emerald-500' : 'text-red-500')}>
                          {fmtPct(r.target_pct)}
                        </div>
                      </td>

                      <td className="px-3 py-3">
                        <div className="font-mono text-slate-400">{fmt(r.stop)}</div>
                        <div className="text-[10px] text-slate-600 mt-0.5">{fmtPct(r.stop_pct)}</div>
                      </td>

                      <td className="px-3 py-3">
                        <span className={cn(
                          'font-semibold',
                          r.expected_move_pct >= 10 ? 'text-emerald-300' :
                          r.expected_move_pct >= 5  ? 'text-sky-300' : 'text-amber-300',
                        )}>
                          {r.expected_move_pct.toFixed(1)}%
                        </span>
                      </td>

                      <td className="px-3 py-3 font-mono text-slate-300">
                        {r.rr != null ? `${r.rr}x` : '—'}
                      </td>

                      <td className={cn('px-3 py-3 font-mono font-semibold', rsiColor)}>
                        {r.rsi != null ? r.rsi : '—'}
                      </td>

                      <td className={cn(
                        'px-3 py-3 font-mono font-semibold',
                        r.roc != null && r.roc > 0 ? 'text-emerald-400' :
                        r.roc != null && r.roc < 0 ? 'text-red-400' : 'text-slate-500',
                      )}>
                        {r.roc != null ? fmtPct(r.roc) : '—'}
                      </td>

                      <td className="px-3 py-3 font-mono text-slate-400">
                        {r.atr_pct.toFixed(1)}%
                      </td>

                      <td className="px-3 py-3">
                        {/* Mini 52W range bar */}
                        <div className="flex items-center gap-1.5 w-24">
                          <span className="text-[10px] text-slate-600 w-5 shrink-0">{pos52}%</span>
                          <div className="flex-1 h-1.5 rounded-full bg-slate-800 relative">
                            <div
                              className={cn(
                                'absolute top-0 h-1.5 w-1.5 rounded-full -translate-x-1/2',
                                pos52 >= 80 ? 'bg-emerald-400' :
                                pos52 <= 20 ? 'bg-red-400' : 'bg-slate-400',
                              )}
                              style={{ left: `${pos52}%` }}
                            />
                          </div>
                        </div>
                        <div className="text-[10px] text-slate-600 mt-0.5">
                          H: {fmt(r.high_52w, 0)} · L: {fmt(r.low_52w, 0)}
                        </div>
                      </td>

                      <td className="px-3 py-3 text-slate-400 text-[11px]">
                        {r.setup}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* ── Methodology note ─────────────────────────────────────────────── */}
      <section className="rounded-xl border border-slate-800/50 bg-slate-950/40 p-4">
        <div className="flex items-start gap-3 text-xs text-slate-500">
          <ShieldAlert className="h-4 w-4 shrink-0 text-slate-600 mt-0.5" />
          <div className="space-y-1">
            <p>
              <span className="text-slate-400 font-medium">Methodology:</span>
              {' '}ATR(14) × {horizon === 'weekly' ? '5' : '20'} trading days sets the expected-move range.
              Probability score = signal consensus (RSI zone, ROC direction, EMA/SMA cross, closing streak) × 0.8 + volatility bonus.
              Targets = ATR × {horizon === 'weekly' ? '5' : '20'} × 0.7; stops = ATR × 1.5 from LTP.
            </p>
            <p>
              <span className="text-slate-400 font-medium">Thresholds:</span>
              {' '}Weekly ≥ 3%; Monthly ≥ 8%. Stocks below threshold are excluded.
              Probability ≥ 80% = high conviction · 65–79% = moderate · 50–64% = watchlist.
            </p>
            <p className="text-slate-600">
              Not financial advice. Past performance does not guarantee future results.
            </p>
          </div>
        </div>
      </section>
    </div>
  );
}
