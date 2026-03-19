'use client';

import { useState } from 'react';
import {
  Activity, TrendingUp, TrendingDown, RefreshCw, Target,
  DollarSign, BarChart3, Globe, ChevronDown, ChevronRight,
  AlertTriangle, Info, CheckCircle, XCircle, Zap,
} from 'lucide-react';
import { cn } from '@/lib/utils';
import {
  usePositionalStatus,
  usePositionalOpenPositions,
  usePositionalClosedTrades,
  useCrossMarketInsights,
  usePositionalScan,
} from '@/hooks/use-positional';
import type {
  PositionalStatus,
  PositionalPosition,
  PositionalClosedTrade,
  CrossMarketInsight,
  VolRegimeCalibration,
  ScoreCalibrationRow,
  FactorRank,
  PositionalMarketStats,
} from '@/hooks/use-positional';

// ─── Helpers ──────────────────────────────────────────────────────────────────

function fmt(n: number | null | undefined, d = 2) {
  if (n == null || !isFinite(n)) return '\u2014';
  return n.toLocaleString('en-IN', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtUsd(n: number | null | undefined, d = 2) {
  if (n == null || !isFinite(n)) return '\u2014';
  return '$' + n.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d });
}
function fmtPct(n: number | null | undefined, sign = true) {
  if (n == null || !isFinite(n)) return '\u2014';
  const s = sign && n > 0 ? '+' : '';
  return `${s}${n.toFixed(2)}%`;
}
function pnlColor(v: number | undefined) {
  if (v == null) return 'text-slate-400';
  return v > 0 ? 'text-emerald-400' : v < 0 ? 'text-red-400' : 'text-slate-400';
}

// ─── Collapsible Section ─────────────────────────────────────────────────────

function Section({ title, subtitle, children, defaultOpen = true }: {
  title: string; subtitle?: string; children: React.ReactNode; defaultOpen?: boolean;
}) {
  const [collapsed, setCollapsed] = useState(!defaultOpen);
  return (
    <div className="rounded border border-slate-800 bg-slate-900/20">
      <button
        onClick={() => setCollapsed(!collapsed)}
        className="flex w-full items-center gap-2 px-4 py-3 text-left hover:bg-slate-800/30 transition-colors"
      >
        {collapsed ? <ChevronRight className="h-4 w-4 text-slate-500" /> : <ChevronDown className="h-4 w-4 text-slate-500" />}
        <span className="text-sm font-semibold text-slate-200">{title}</span>
        {subtitle && <span className="text-xs text-slate-500 ml-2">{subtitle}</span>}
      </button>
      {!collapsed && <div className="px-4 pb-4">{children}</div>}
    </div>
  );
}

// ─── Summary Card ────────────────────────────────────────────────────────────

function SummaryCard({ label, value, sub, color = 'text-slate-100', icon: Icon }: {
  label: string; value: string; sub?: string; color?: string;
  icon?: React.ComponentType<{ className?: string }>;
}) {
  return (
    <div className="rounded border border-slate-800 bg-slate-900/50 px-4 py-3">
      <div className="flex items-center gap-2 mb-1">
        {Icon && <Icon className="h-3.5 w-3.5 text-slate-500" />}
        <span className="text-[11px] font-mono uppercase tracking-wider text-slate-500">{label}</span>
      </div>
      <div className={cn('text-lg font-mono font-bold', color)}>{value}</div>
      {sub && <div className="text-[10px] font-mono text-slate-500 mt-0.5">{sub}</div>}
    </div>
  );
}

// ─── Market Account Card ─────────────────────────────────────────────────────

function MarketCard({ title, stats, currency }: {
  title: string;
  stats: PositionalMarketStats | undefined;
  currency: string;
}) {
  if (!stats) return null;
  return (
    <div className="rounded border border-slate-800 bg-slate-900/40 p-4 flex-1">
      <h3 className="text-sm font-semibold text-slate-300 mb-3 flex items-center gap-2">
        <Globe className="h-4 w-4 text-sky-400" />
        {title}
      </h3>
      <div className="grid grid-cols-4 gap-3 text-center">
        <div>
          <div className="text-[10px] font-mono text-slate-500 uppercase">Open</div>
          <div className="text-sm font-mono font-bold text-sky-400">{stats.open}</div>
        </div>
        <div>
          <div className="text-[10px] font-mono text-slate-500 uppercase">Closed</div>
          <div className="text-sm font-mono font-bold text-slate-300">{stats.closed}</div>
        </div>
        <div>
          <div className="text-[10px] font-mono text-slate-500 uppercase">PnL</div>
          <div className={cn('text-sm font-mono font-bold', pnlColor(stats.pnl))}>
            {currency === 'USD' ? fmtUsd(stats.pnl) : fmt(stats.pnl)}
          </div>
        </div>
        <div>
          <div className="text-[10px] font-mono text-slate-500 uppercase">Win Rate</div>
          <div className="text-sm font-mono font-bold text-slate-300">{fmtPct(stats.win_rate, false)}</div>
        </div>
      </div>
    </div>
  );
}

// ─── Insight Card ────────────────────────────────────────────────────────────

function InsightCard({ insight }: { insight: CrossMarketInsight }) {
  const highConf = insight.confidence >= 0.9;
  return (
    <div className={cn(
      'rounded border bg-slate-900/40 p-3',
      highConf ? 'border-emerald-500/30' : 'border-sky-500/30'
    )}>
      <div className="flex items-start gap-2">
        {highConf
          ? <CheckCircle className="h-4 w-4 mt-0.5 shrink-0 text-emerald-400" />
          : <Info className="h-4 w-4 mt-0.5 shrink-0 text-sky-400" />
        }
        <div>
          <div className="text-xs font-semibold text-slate-200">{insight.title}</div>
          <div className="text-[11px] text-slate-400 mt-0.5">{insight.description}</div>
          <div className="text-[10px] text-amber-400/80 mt-1 italic">{insight.action}</div>
          <span className="inline-block mt-1 rounded bg-slate-800 px-1.5 py-0.5 text-[9px] font-mono text-slate-500">
            Confidence: {(insight.confidence * 100).toFixed(0)}%
          </span>
        </div>
      </div>
    </div>
  );
}

// ─── Main Page ───────────────────────────────────────────────────────────────

export default function PositionalDashboardPage() {
  const { data: status, isLoading: statusLoading } = usePositionalStatus();
  const { data: openData, isLoading: openLoading } = usePositionalOpenPositions();
  const { data: insightsData, isLoading: insightsLoading } = useCrossMarketInsights();
  const scanMutation = usePositionalScan();

  const [closedMarketFilter, setClosedMarketFilter] = useState<string>('all');
  const { data: closedData, isLoading: closedLoading } = usePositionalClosedTrades(closedMarketFilter);

  const openPositions: PositionalPosition[] = (openData as PositionalPosition[] | undefined) ?? status?.open_positions ?? [];
  const closedTrades: PositionalClosedTrade[] = (closedData as PositionalClosedTrade[] | undefined) ?? [];
  const insights = insightsData?.insights ?? [];
  const volCalibration = insightsData?.vol_regime_calibration ?? [];
  const scoreCalibration = insightsData?.score_calibration ?? [];
  const factorRank = insightsData?.factor_rank ?? [];
  const baselines = insightsData?.baselines;

  const handleScan = () => {
    scanMutation.mutate();
  };

  return (
    <div className="mx-auto max-w-[1600px] space-y-4">
      {/* ── Header ─────────────────────────────────────────────────────── */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-3">
          <Target className="h-5 w-5 text-sky-400" />
          <h1 className="text-lg font-bold text-slate-100">Positional Trading Dashboard</h1>
          {status && (
            <span className={cn(
              'rounded px-2 py-0.5 text-[10px] font-mono font-bold uppercase tracking-wider',
              status.enabled
                ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40'
                : 'bg-red-500/15 text-red-400 border border-red-500/40'
            )}>
              {status.enabled ? 'Enabled' : 'Disabled'}
            </span>
          )}
        </div>
        <div className="flex items-center gap-2">
          {status?.last_scan && (
            <span className="text-[10px] font-mono text-slate-500">
              Last scan: {new Date(status.last_scan).toLocaleString()}
            </span>
          )}
          <button
            onClick={handleScan}
            disabled={scanMutation.isPending}
            className={cn(
              'flex items-center gap-1.5 rounded px-3 py-1.5 text-xs font-mono font-semibold transition-colors',
              scanMutation.isPending
                ? 'bg-slate-800 text-slate-500 cursor-not-allowed'
                : 'bg-sky-500/15 text-sky-300 border border-sky-500/40 hover:bg-sky-500/25'
            )}
          >
            <Zap className={cn('h-3.5 w-3.5', scanMutation.isPending && 'animate-pulse')} />
            {scanMutation.isPending ? 'Scanning...' : 'Trigger Scan'}
          </button>
        </div>
      </div>

      {scanMutation.isSuccess && (
        <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-3 py-2 text-xs text-emerald-300 font-mono">
          Scan complete. Found {scanMutation.data?.open_count ?? 0} positions.
        </div>
      )}

      {/* ── Summary Cards ──────────────────────────────────────────────── */}
      {statusLoading ? (
        <div className="grid grid-cols-5 gap-3">
          {Array.from({ length: 5 }).map((_, i) => (
            <div key={i} className="rounded border border-slate-800 bg-slate-900/50 px-4 py-3 animate-pulse h-20" />
          ))}
        </div>
      ) : status ? (
        <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-3">
          <SummaryCard
            label="Total Capital"
            value={fmt(status.capital, 0)}
            sub={`NSE: ${status.nse_stats.open} pos | US: ${status.us_stats.open} pos`}
            icon={DollarSign}
          />
          <SummaryCard
            label="Open Positions"
            value={String(status.open_count)}
            sub={`NSE: ${status.nse_stats.open} | US: ${status.us_stats.open}`}
            color="text-sky-400"
            icon={Activity}
          />
          <SummaryCard
            label="Closed Trades"
            value={String(status.total_closed)}
            sub={`NSE: ${status.nse_stats.closed} | US: ${status.us_stats.closed}`}
            icon={BarChart3}
          />
          <SummaryCard
            label="Total PnL"
            value={fmt(status.total_pnl, 0)}
            color={pnlColor(status.total_pnl)}
            icon={status.total_pnl >= 0 ? TrendingUp : TrendingDown}
          />
          <SummaryCard
            label="Win Rate"
            value={fmtPct(status.win_rate, false)}
            sub={`Avg hold: ${status.avg_holding_days.toFixed(1)} days`}
            icon={Target}
          />
        </div>
      ) : null}

      {/* ── Market Split ───────────────────────────────────────────────── */}
      {status && (
        <div className="flex gap-3">
          <MarketCard title="NSE Account" stats={status.nse_stats} currency="INR" />
          <MarketCard title="US Account" stats={status.us_stats} currency="USD" />
        </div>
      )}

      {/* ── Open Positions ─────────────────────────────────────────────── */}
      <Section title="Open Positions" subtitle={`${openPositions.length} active`}>
        {openLoading && !openPositions.length ? (
          <div className="text-xs text-slate-500 font-mono py-4 text-center animate-pulse">Loading positions...</div>
        ) : openPositions.length === 0 ? (
          <div className="text-xs text-slate-500 font-mono py-4 text-center">No open positions. Trigger a scan to find setups.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs font-mono">
              <thead>
                <tr className="border-b border-slate-800 text-slate-500 uppercase tracking-wider">
                  <th className="pb-2 text-left pr-3">Symbol</th>
                  <th className="pb-2 text-left pr-3">Market</th>
                  <th className="pb-2 text-left pr-3">Entry Date</th>
                  <th className="pb-2 text-right pr-3">Entry Price</th>
                  <th className="pb-2 text-right pr-3">Score</th>
                  <th className="pb-2 text-right pr-3">Prob%</th>
                  <th className="pb-2 text-right pr-3">Target%</th>
                  <th className="pb-2 text-right pr-3">Stop%</th>
                  <th className="pb-2 text-left pr-3">Strength</th>
                  <th className="pb-2 text-left">Setups</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/50">
                {openPositions.map((pos, i) => (
                  <tr key={`${pos.symbol}-${i}`} className="hover:bg-slate-800/30 transition-colors">
                    <td className="py-2 pr-3 font-semibold text-slate-200">{pos.symbol}</td>
                    <td className="py-2 pr-3">
                      <span className={cn(
                        'rounded px-1.5 py-0.5 text-[10px] font-bold',
                        pos.market === 'NSE' ? 'bg-amber-500/15 text-amber-300' : 'bg-sky-500/15 text-sky-300'
                      )}>
                        {pos.market}
                      </span>
                    </td>
                    <td className="py-2 pr-3 text-slate-400">{new Date(pos.entry_date).toLocaleDateString()}</td>
                    <td className="py-2 pr-3 text-right text-slate-300">{fmt(pos.entry_price)}</td>
                    <td className="py-2 pr-3 text-right text-slate-200">{pos.composite_score.toFixed(1)}</td>
                    <td className={cn('py-2 pr-3 text-right font-bold',
                      pos.probability >= 25 ? 'text-emerald-400' : pos.probability >= 20 ? 'text-sky-400' : 'text-slate-400'
                    )}>
                      {pos.probability.toFixed(1)}%
                    </td>
                    <td className="py-2 pr-3 text-right text-emerald-400/70">+{pos.target_pct.toFixed(1)}%</td>
                    <td className="py-2 pr-3 text-right text-red-400/70">-{pos.stop_pct.toFixed(1)}%</td>
                    <td className="py-2 pr-3">
                      <span className={cn(
                        'rounded px-1.5 py-0.5 text-[10px] font-bold uppercase',
                        pos.strength === 'strong'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-sky-500/15 text-sky-300'
                      )}>
                        {pos.strength}
                      </span>
                    </td>
                    <td className="py-2 text-slate-500">
                      {pos.setups.length > 0 ? pos.setups.join(', ') : '\u2014'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      {/* ── Closed Trades ──────────────────────────────────────────────── */}
      <Section title="Closed Trades" subtitle={`${closedTrades.length} trades`}>
        <div className="flex items-center gap-1 mb-3">
          {['all', 'NSE', 'US'].map((m) => (
            <button
              key={m}
              onClick={() => setClosedMarketFilter(m)}
              className={cn(
                'rounded px-3 py-1 text-[11px] font-mono font-semibold uppercase transition-colors',
                closedMarketFilter === m
                  ? 'bg-slate-700 text-slate-100'
                  : 'text-slate-500 hover:bg-slate-800 hover:text-slate-300'
              )}
            >
              {m === 'all' ? 'All' : m}
            </button>
          ))}
        </div>

        {closedLoading ? (
          <div className="text-xs text-slate-500 font-mono py-4 text-center animate-pulse">Loading trades...</div>
        ) : closedTrades.length === 0 ? (
          <div className="text-xs text-slate-500 font-mono py-4 text-center">No closed trades yet. Positions will close on target, stop, or holding period expiry.</div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs font-mono">
              <thead>
                <tr className="border-b border-slate-800 text-slate-500 uppercase tracking-wider">
                  <th className="pb-2 text-left pr-3">Symbol</th>
                  <th className="pb-2 text-left pr-3">Market</th>
                  <th className="pb-2 text-right pr-3">Entry</th>
                  <th className="pb-2 text-right pr-3">Exit</th>
                  <th className="pb-2 text-right pr-3">PnL</th>
                  <th className="pb-2 text-right pr-3">PnL%</th>
                  <th className="pb-2 text-right pr-3">Days</th>
                  <th className="pb-2 text-left pr-3">Exit Reason</th>
                  <th className="pb-2 text-left">Result</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/50">
                {closedTrades.map((t, i) => (
                  <tr key={`${t.symbol}-${i}`} className="hover:bg-slate-800/30 transition-colors">
                    <td className="py-2 pr-3 font-semibold text-slate-200">{t.symbol}</td>
                    <td className="py-2 pr-3">
                      <span className={cn(
                        'rounded px-1.5 py-0.5 text-[10px] font-bold',
                        t.market === 'NSE' ? 'bg-amber-500/15 text-amber-300' : 'bg-sky-500/15 text-sky-300'
                      )}>
                        {t.market}
                      </span>
                    </td>
                    <td className="py-2 pr-3 text-right text-slate-300">{fmt(t.entry_price)}</td>
                    <td className="py-2 pr-3 text-right text-slate-300">{fmt(t.exit_price)}</td>
                    <td className={cn('py-2 pr-3 text-right font-bold', pnlColor(t.pnl))}>
                      {fmt(t.pnl)}
                    </td>
                    <td className={cn('py-2 pr-3 text-right font-bold', pnlColor(t.pnl_pct))}>
                      {fmtPct(t.pnl_pct)}
                    </td>
                    <td className="py-2 pr-3 text-right text-slate-400">{t.days_held}</td>
                    <td className="py-2 pr-3 text-slate-400">{t.exit_reason || '\u2014'}</td>
                    <td className="py-2">
                      <span className={cn(
                        'rounded px-1.5 py-0.5 text-[10px] font-bold uppercase',
                        t.pnl >= 0
                          ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/40'
                          : 'bg-red-500/15 text-red-400 border border-red-500/40'
                      )}>
                        {t.pnl >= 0 ? 'WIN' : 'LOSS'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Section>

      {/* ── Market Baselines ───────────────────────────────────────────── */}
      {baselines && (
        <Section title="Market Baselines" subtitle="~1M symbol-days analyzed">
          <div className="grid grid-cols-2 gap-4">
            {Object.entries(baselines).map(([key, b]) => (
              <div key={key} className="rounded border border-slate-800 bg-slate-900/40 p-4">
                <h4 className="text-sm font-semibold text-slate-300 mb-3">{b.market} Market</h4>
                <div className="grid grid-cols-3 gap-y-2 text-xs font-mono">
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase">Symbol-Days</div>
                    <div className="text-slate-200">{b.total_symbol_days.toLocaleString()}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase">Bull +5% Rate</div>
                    <div className="text-emerald-400">{b.bull_5pct_rate}%</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase">Bull +10% Rate</div>
                    <div className="text-emerald-400">{b.bull_10pct_rate}%</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase">Avg 5d Return</div>
                    <div className={pnlColor(b.avg_5d_return)}>{fmtPct(b.avg_5d_return)}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase">Avg MFE (5d)</div>
                    <div className="text-emerald-400/80">{fmtPct(b.avg_mfe_5d)}</div>
                  </div>
                  <div>
                    <div className="text-[10px] text-slate-500 uppercase">Avg MAE (5d)</div>
                    <div className="text-red-400/80">{fmtPct(b.avg_mae_5d)}</div>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </Section>
      )}

      {/* ── Cross-Market Insights ──────────────────────────────────────── */}
      <Section title="Cross-Market Insights" subtitle="Universal patterns from NSE + US" defaultOpen={true}>
        {insightsLoading ? (
          <div className="text-xs text-slate-500 font-mono py-4 text-center animate-pulse">Loading insights...</div>
        ) : (
          <div className="space-y-4">
            {/* Universal Insights */}
            {insights.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">Universal Trading Rules</h4>
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-2">
                  {insights.map((ins) => (
                    <InsightCard key={ins.id} insight={ins} />
                  ))}
                </div>
              </div>
            )}

            {/* Vol Regime Comparison */}
            {volCalibration.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">Volatility Regime Calibration</h4>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs font-mono">
                    <thead>
                      <tr className="border-b border-slate-800 text-slate-500 uppercase tracking-wider">
                        <th className="pb-2 text-left pr-3">Regime</th>
                        <th className="pb-2 text-right pr-3">NSE Hit%</th>
                        <th className="pb-2 text-right pr-3">US Hit%</th>
                        <th className="pb-2 text-right pr-3">Universal</th>
                        <th className="pb-2 text-left pr-3">Option Strategy</th>
                        <th className="pb-2 text-left">Confidence</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/50">
                      {volCalibration.map((row) => (
                        <tr key={row.regime} className="hover:bg-slate-800/30 transition-colors">
                          <td className="py-2 pr-3 font-semibold text-slate-200 capitalize">{row.regime.replace(/_/g, ' ')}</td>
                          <td className={cn('py-2 pr-3 text-right', row.nse_hit_rate >= 16 ? 'text-emerald-400' : 'text-slate-400')}>
                            {row.nse_hit_rate.toFixed(1)}%
                          </td>
                          <td className={cn('py-2 pr-3 text-right', row.us_hit_rate >= 13 ? 'text-emerald-400' : 'text-slate-400')}>
                            {row.us_hit_rate.toFixed(1)}%
                          </td>
                          <td className="py-2 pr-3 text-right font-bold text-sky-400">{row.universal_hit_rate.toFixed(1)}%</td>
                          <td className="py-2 pr-3 text-slate-400 text-[10px]">{row.option_strategy}</td>
                          <td className="py-2">
                            <span className={cn(
                              'rounded px-1.5 py-0.5 text-[10px] font-bold uppercase',
                              row.confidence === 'high'
                                ? 'bg-emerald-500/15 text-emerald-300'
                                : 'bg-amber-500/15 text-amber-300'
                            )}>
                              {row.confidence}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Score Calibration */}
            {scoreCalibration.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">Score Calibration (Hit Rate by Score Bucket)</h4>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs font-mono">
                    <thead>
                      <tr className="border-b border-slate-800 text-slate-500 uppercase tracking-wider">
                        <th className="pb-2 text-left pr-3">Score Range</th>
                        <th className="pb-2 text-right pr-3">NSE Hit%</th>
                        <th className="pb-2 text-right pr-3">US Hit%</th>
                        <th className="pb-2 text-right pr-3">Universal</th>
                        <th className="pb-2 text-left">Edge Rating</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/50">
                      {scoreCalibration.map((row) => (
                        <tr key={row.range.join('-')} className="hover:bg-slate-800/30 transition-colors">
                          <td className="py-2 pr-3 font-semibold text-slate-200">{row.range[0]}-{row.range[1]}</td>
                          <td className={cn('py-2 pr-3 text-right', row.nse_hit_rate >= 16 ? 'text-emerald-400' : 'text-slate-400')}>
                            {row.nse_hit_rate.toFixed(1)}%
                          </td>
                          <td className={cn('py-2 pr-3 text-right', row.us_hit_rate >= 13 ? 'text-emerald-400' : 'text-slate-400')}>
                            {row.us_hit_rate.toFixed(1)}%
                          </td>
                          <td className="py-2 pr-3 text-right font-bold text-sky-400">{row.universal_hit_rate.toFixed(1)}%</td>
                          <td className="py-2">
                            <span className={cn(
                              'rounded px-1.5 py-0.5 text-[10px] font-bold uppercase',
                              row.edge_rating === 'strong' ? 'bg-emerald-500/15 text-emerald-300' :
                              row.edge_rating === 'moderate' ? 'bg-sky-500/15 text-sky-300' :
                              row.edge_rating === 'neutral' ? 'bg-slate-600/30 text-slate-400' :
                              'bg-red-500/15 text-red-400'
                            )}>
                              {row.edge_rating}
                            </span>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}

            {/* Factor Rankings */}
            {factorRank.length > 0 && (
              <div>
                <h4 className="text-xs font-semibold text-slate-400 uppercase tracking-wider mb-2">Universal Factor Rankings</h4>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs font-mono">
                    <thead>
                      <tr className="border-b border-slate-800 text-slate-500 uppercase tracking-wider">
                        <th className="pb-2 text-left pr-3">#</th>
                        <th className="pb-2 text-left pr-3">Factor</th>
                        <th className="pb-2 text-right pr-3">Avg Corr</th>
                        <th className="pb-2 text-left">Description</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-800/50">
                      {factorRank.map((row, i) => (
                        <tr key={row.factor} className="hover:bg-slate-800/30 transition-colors">
                          <td className="py-2 pr-3 text-slate-500">{i + 1}</td>
                          <td className="py-2 pr-3 font-semibold text-slate-200">{row.factor}</td>
                          <td className={cn('py-2 pr-3 text-right font-bold',
                            row.avg_corr > 0 ? 'text-emerald-400' : 'text-red-400'
                          )}>
                            {row.avg_corr > 0 ? '+' : ''}{row.avg_corr.toFixed(3)}
                          </td>
                          <td className="py-2 text-slate-400">{row.description}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>
        )}
      </Section>
    </div>
  );
}
