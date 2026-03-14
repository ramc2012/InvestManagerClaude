'use client';

import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { Activity, BarChart2, Zap, Clock, AlertCircle, CheckCircle2, RefreshCw, Brain, TrendingUp, Shield, Send } from 'lucide-react';
import { apiFetch } from '@/lib/api';
import { cn } from '@/lib/utils';

// ─── Types ────────────────────────────────────────────────────────────────────

interface PublisherStats {
  running: boolean;
  nats_connected: boolean;
  kafka_connected: boolean;
  published: number;
  dropped: number;
  errors: number;
  queue_depth: number;
  subjects: Record<string, number>;
  started_at: string | null;
  analytics_sink: {
    started: boolean;
    enabled: boolean;
    written: number;
    errors: number;
    clickhouse: boolean;
    database: string;
  };
}

interface ConsumerSnapshot {
  running: boolean;
  source: string;
  consumed: number;
  errors: number;
  queue_depth: number;
  queue_high_water: number;
  sink: { started: boolean; enabled: boolean; written: number; errors: number };
}

interface ExecStatsResponse {
  publisher: PublisherStats;
  consumer: ConsumerSnapshot;
}

interface SignalRow {
  event_time: string;
  event_type: string;
  symbol: string;
  strategy: string;
  market: string;
  order_id: string;
  trade_id: string;
  payload?: string;
}

interface PnlRow {
  strategy?: string;
  symbol?: string;
  market?: string;
  signals: number;
  orders: number;
  closed_trades: number;
  rejections: number;
  first_event: string;
  last_event: string;
}

// ─── Hooks ────────────────────────────────────────────────────────────────────

function useExecStats() {
  return useQuery<ExecStatsResponse>({
    queryKey: ['exec-stats'],
    queryFn: () => apiFetch('/analytics/exec/stats'),
    refetchInterval: 10_000,
  });
}

function useExecSignals(hours: number, eventType: string) {
  return useQuery<{ rows: SignalRow[]; count: number }>({
    queryKey: ['exec-signals', hours, eventType],
    queryFn: () => apiFetch(`/analytics/exec/signals?hours=${hours}${eventType ? `&event_type=${eventType}` : ''}&limit=200`),
    refetchInterval: 30_000,
    enabled: true,
  });
}

function useExecBrainLog(hours: number) {
  return useQuery<{ rows: SignalRow[]; count: number }>({
    queryKey: ['exec-brain-log', hours],
    queryFn: () => apiFetch(`/analytics/exec/signals?hours=${hours}&event_type=thinking&limit=50`),
    refetchInterval: 30_000,
  });
}

function useExecOrderLog(hours: number) {
  return useQuery<{ rows: SignalRow[]; count: number }>({
    queryKey: ['exec-order-log', hours],
    queryFn: () => apiFetch(`/analytics/exec/signals?hours=${hours}&event_type=signal_generated&limit=50`),
    refetchInterval: 30_000,
  });
}

function useExecPnl(days: number, groupBy: string) {
  return useQuery<{ rows: PnlRow[]; group_by: string; days: number }>({
    queryKey: ['exec-pnl', days, groupBy],
    queryFn: () => apiFetch(`/analytics/exec/pnl?days=${days}&group_by=${groupBy}`),
    refetchInterval: 60_000,
  });
}

// ─── Sub-components ───────────────────────────────────────────────────────────

function StatCard({ label, value, sub, ok }: { label: string; value: string | number; sub?: string; ok?: boolean }) {
  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
      <div className="flex items-center justify-between mb-1">
        <span className="text-xs text-slate-500">{label}</span>
        {ok !== undefined && (
          ok
            ? <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
            : <AlertCircle className="h-3.5 w-3.5 text-amber-400" />
        )}
      </div>
      <p className="text-xl font-bold text-slate-100">{value}</p>
      {sub && <p className="mt-0.5 text-[11px] text-slate-500">{sub}</p>}
    </div>
  );
}

function PublisherSection({ data }: { data: ExecStatsResponse }) {
  const p = data.publisher;
  const c = data.consumer;
  const sink = p.analytics_sink;

  return (
    <div className="space-y-4">
      <h3 className="text-sm font-semibold text-slate-300 flex items-center gap-2">
        <Zap className="h-4 w-4 text-amber-400" /> Event Publisher
      </h3>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatCard label="Status"    value={p.running ? 'Running' : 'Stopped'} ok={p.running} />
        <StatCard label="NATS"      value={p.nats_connected ? 'Connected' : 'Off'} ok={p.nats_connected} />
        <StatCard label="Published" value={p.published.toLocaleString()} sub="total events" />
        <StatCard label="Dropped"   value={p.dropped.toLocaleString()} sub={`${p.errors} errors`} ok={p.dropped === 0} />
      </div>

      <div className="rounded-xl border border-slate-800 bg-slate-900 p-4">
        <p className="text-xs text-slate-500 mb-2">Events per subject</p>
        <div className="space-y-1.5">
          {Object.entries(p.subjects).length === 0 && (
            <p className="text-xs text-slate-600 italic">No events published yet — agent must be running</p>
          )}
          {Object.entries(p.subjects).map(([subj, count]) => (
            <div key={subj} className="flex items-center gap-2 text-xs font-mono">
              <span className="text-emerald-400 w-44 shrink-0 truncate">{subj}</span>
              <div className="flex-1 bg-slate-800 rounded-full h-1.5">
                <div
                  className="bg-emerald-500 h-1.5 rounded-full"
                  style={{ width: `${Math.min(100, (count / Math.max(...Object.values(p.subjects))) * 100)}%` }}
                />
              </div>
              <span className="text-slate-400 w-16 text-right">{count.toLocaleString()}</span>
            </div>
          ))}
        </div>
      </div>

      <h3 className="text-sm font-semibold text-slate-300 flex items-center gap-2 pt-2">
        <Activity className="h-4 w-4 text-blue-400" /> Analytics Sink (ClickHouse)
      </h3>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatCard label="Sink"     value={sink.started ? 'Active' : 'Inactive'} ok={sink.started} sub={sink.database} />
        <StatCard label="Written"  value={sink.written.toLocaleString()} sub="rows to ClickHouse" />
        <StatCard label="Consumer" value={c.running ? `${c.source.toUpperCase()}` : 'Off'} ok={c.running} sub={`${c.consumed} consumed`} />
        <StatCard label="Queue"    value={c.queue_depth} sub={`HWM ${c.queue_high_water}`} ok={c.queue_depth < 500} />
      </div>
    </div>
  );
}

function eventTypeIcon(t: string) {
  if (t === 'thinking')        return <Brain className="h-3 w-3 text-violet-400" />;
  if (t === 'signal_generated') return <TrendingUp className="h-3 w-3 text-blue-400" />;
  if (t === 'risk_check_failed') return <Shield className="h-3 w-3 text-amber-400" />;
  if (t === 'order_placed' || t === 'order_placing') return <Send className="h-3 w-3 text-emerald-400" />;
  if (t === 'order_rejected') return <AlertCircle className="h-3 w-3 text-red-400" />;
  return <Activity className="h-3 w-3 text-slate-400" />;
}

function BrainLogSection({ hours }: { hours: number }) {
  const { data: thinkData, isLoading: thinkLoading } = useExecBrainLog(hours);
  const { data: sigData, isLoading: sigLoading } = useExecOrderLog(hours);
  const [tab, setTab] = useState<'thinking' | 'signals'>('thinking');

  const rows = tab === 'thinking' ? thinkData?.rows ?? [] : sigData?.rows ?? [];
  const count = tab === 'thinking' ? thinkData?.count ?? 0 : sigData?.count ?? 0;
  const isLoading = tab === 'thinking' ? thinkLoading : sigLoading;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-300 flex items-center gap-2">
          <Brain className="h-4 w-4 text-violet-400" /> Agent Brain Log
        </h3>
        <div className="flex gap-1">
          {(['thinking', 'signals'] as const).map(t => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={cn(
                'rounded-lg px-2.5 py-1 text-xs font-medium',
                tab === t
                  ? 'bg-violet-500/20 text-violet-300 border border-violet-500/40'
                  : 'border border-slate-700 bg-slate-900 text-slate-400 hover:bg-slate-800'
              )}
            >
              {t === 'thinking' ? '🧠 Observations' : '📈 Signals'}
            </button>
          ))}
        </div>
        {count > 0 && <span className="text-xs text-slate-500">{count} entries</span>}
      </div>

      {isLoading ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-4 text-center text-sm text-slate-500">Loading…</div>
      ) : rows.length === 0 ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-500">
          No {tab === 'thinking' ? 'observation summaries' : 'signals'} in the past {hours < 24 ? `${hours}h` : `${hours / 24}d`}.
          {tab === 'thinking' && <><br /><span className="text-[11px]">Observations are emitted every N minutes when the agent is running.</span></>}
        </div>
      ) : (
        <div className="rounded-xl border border-slate-800 bg-slate-900 divide-y divide-slate-800/60 max-h-72 overflow-y-auto">
          {rows.map((row, i) => {
            let parsed: { title?: string; message?: string; metadata?: Record<string, unknown> } = {};
            try { parsed = JSON.parse(row.payload ?? '{}'); } catch { /* skip */ }
            return (
              <div key={i} className="flex gap-3 px-3 py-2.5 hover:bg-slate-800/40">
                <div className="mt-0.5 shrink-0">{eventTypeIcon(row.event_type)}</div>
                <div className="flex-1 min-w-0">
                  <div className="flex items-center gap-2 flex-wrap">
                    <span className="text-[10px] text-slate-500 font-mono">{row.event_time?.slice(11, 19)}</span>
                    <span className="text-xs font-medium text-slate-200 truncate">{parsed.title || row.event_type}</span>
                    {row.symbol && (
                      <span className="rounded bg-slate-800 px-1.5 py-0.5 text-[10px] text-slate-400 font-mono">
                        {row.symbol.split(':').pop()}
                      </span>
                    )}
                    {row.market && <span className="text-[10px] text-slate-600">{row.market}</span>}
                  </div>
                  {parsed.message && (
                    <p className="mt-0.5 text-xs text-slate-400 leading-relaxed">{parsed.message}</p>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

function SignalsTable({ hours, eventType, setEventType }: { hours: number; eventType: string; setEventType: (v: string) => void }) {
  const { data, isLoading, refetch } = useExecSignals(hours, eventType);
  const EVENT_TYPES = ['', 'signal_generated', 'order_placed', 'order_filled', 'order_rejected', 'position_opened', 'position_closed'];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-300 flex items-center gap-2">
          <BarChart2 className="h-4 w-4 text-blue-400" /> Recent Events
        </h3>
        <select
          value={eventType}
          onChange={e => setEventType(e.target.value)}
          className="rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-xs text-slate-300"
        >
          {EVENT_TYPES.map(et => (
            <option key={et} value={et}>{et || 'All types'}</option>
          ))}
        </select>
        <button
          onClick={() => refetch()}
          disabled={isLoading}
          className="ml-auto rounded-lg border border-slate-700 bg-slate-800 px-2 py-1 text-xs text-slate-300 hover:bg-slate-700"
        >
          <RefreshCw className={cn('h-3 w-3', isLoading && 'animate-spin')} />
        </button>
        {data && <span className="text-xs text-slate-500">{data.count} rows</span>}
      </div>

      {!data?.rows.length ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-500">
          {isLoading ? 'Loading…' : 'No events yet — ClickHouse collects data once the agent is running and CLICKHOUSE_ENABLED=true'}
        </div>
      ) : (
        <div className="rounded-xl border border-slate-800 bg-slate-900 overflow-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-500">
                <th className="px-3 py-2 text-left">Time</th>
                <th className="px-3 py-2 text-left">Type</th>
                <th className="px-3 py-2 text-left">Symbol</th>
                <th className="px-3 py-2 text-left">Strategy</th>
                <th className="px-3 py-2 text-left">Market</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, i) => (
                <tr key={i} className="border-b border-slate-800/50 hover:bg-slate-800/40">
                  <td className="px-3 py-1.5 text-slate-400 font-mono whitespace-nowrap">
                    {row.event_time?.slice(11, 19) ?? '—'}
                  </td>
                  <td className="px-3 py-1.5">
                    <span className={cn(
                      'rounded px-1.5 py-0.5 font-mono',
                      row.event_type === 'order_filled'    ? 'bg-emerald-500/20 text-emerald-300' :
                      row.event_type === 'order_rejected'  ? 'bg-red-500/20 text-red-300' :
                      row.event_type === 'signal_generated'? 'bg-blue-500/20 text-blue-300' :
                      'bg-slate-700 text-slate-300'
                    )}>
                      {row.event_type}
                    </span>
                  </td>
                  <td className="px-3 py-1.5 text-slate-200 font-mono">{row.symbol || '—'}</td>
                  <td className="px-3 py-1.5 text-slate-400">{row.strategy || '—'}</td>
                  <td className="px-3 py-1.5 text-slate-500">{row.market || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

function PnlTable({ days, groupBy, setGroupBy }: { days: number; groupBy: string; setGroupBy: (v: string) => void }) {
  const { data, isLoading } = useExecPnl(days, groupBy);
  const groupKey = groupBy as keyof PnlRow;

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-sm font-semibold text-slate-300 flex items-center gap-2">
          <Clock className="h-4 w-4 text-purple-400" /> Activity by {groupBy.charAt(0).toUpperCase() + groupBy.slice(1)}
        </h3>
        {['strategy', 'symbol', 'market'].map(g => (
          <button
            key={g}
            onClick={() => setGroupBy(g)}
            className={cn(
              'rounded-lg px-2.5 py-1 text-xs font-medium',
              groupBy === g
                ? 'bg-slate-700 text-slate-100'
                : 'border border-slate-700 bg-slate-900 text-slate-400 hover:bg-slate-800'
            )}
          >
            {g.charAt(0).toUpperCase() + g.slice(1)}
          </button>
        ))}
      </div>

      {!data?.rows.length ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-500">
          {isLoading ? 'Loading…' : `No data for past ${days} days — ClickHouse must be enabled and agent must have run`}
        </div>
      ) : (
        <div className="rounded-xl border border-slate-800 bg-slate-900 overflow-auto">
          <table className="w-full text-xs">
            <thead>
              <tr className="border-b border-slate-800 text-slate-500">
                <th className="px-3 py-2 text-left">{groupBy.charAt(0).toUpperCase() + groupBy.slice(1)}</th>
                <th className="px-3 py-2 text-right">Signals</th>
                <th className="px-3 py-2 text-right">Orders</th>
                <th className="px-3 py-2 text-right">Closed</th>
                <th className="px-3 py-2 text-right">Rejected</th>
                <th className="px-3 py-2 text-left">Last active</th>
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, i) => (
                <tr key={i} className="border-b border-slate-800/50 hover:bg-slate-800/40">
                  <td className="px-3 py-1.5 text-slate-200 font-mono">{String(row[groupKey] ?? '—')}</td>
                  <td className="px-3 py-1.5 text-right text-blue-300">{row.signals}</td>
                  <td className="px-3 py-1.5 text-right text-slate-300">{row.orders}</td>
                  <td className="px-3 py-1.5 text-right text-emerald-300">{row.closed_trades}</td>
                  <td className="px-3 py-1.5 text-right text-red-400">{row.rejections}</td>
                  <td className="px-3 py-1.5 text-slate-500 font-mono whitespace-nowrap">
                    {row.last_event?.slice(0, 16).replace('T', ' ') ?? '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function ExecutionAnalyticsPage() {
  const [hours, setHours] = useState(24);
  const [days, setDays] = useState(7);
  const [eventType, setEventType] = useState('');
  const [groupBy, setGroupBy] = useState('strategy');

  const { data: statsData, isLoading: statsLoading } = useExecStats();

  return (
    <div className="space-y-6 p-4 sm:p-6">
      {/* Header */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-100 flex items-center gap-2">
            <Zap className="h-5 w-5 text-amber-400" /> Execution Analytics
          </h2>
          <p className="mt-1 text-sm text-slate-400">
            Live publisher stats, signal history and activity breakdown from NATS + ClickHouse
          </p>
        </div>
        <div className="flex items-center gap-2">
          <label className="text-xs text-slate-500">Look-back:</label>
          {[6, 24, 48, 168].map(h => (
            <button
              key={h}
              onClick={() => setHours(h)}
              className={cn(
                'rounded-lg px-2.5 py-1 text-xs font-medium',
                hours === h
                  ? 'bg-amber-500/20 text-amber-300 border border-amber-500/40'
                  : 'border border-slate-700 bg-slate-900 text-slate-400 hover:bg-slate-800'
              )}
            >
              {h < 24 ? `${h}h` : `${h / 24}d`}
            </button>
          ))}
        </div>
      </div>

      {/* Publisher / Consumer Stats */}
      {statsLoading ? (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-500">
          Loading publisher stats…
        </div>
      ) : statsData ? (
        <PublisherSection data={statsData} />
      ) : (
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-6 text-center text-sm text-slate-500">
          Could not reach backend
        </div>
      )}

      {/* Agent Brain Log — thinking + signals from ClickHouse */}
      <BrainLogSection hours={hours} />

      {/* Signal event table */}
      <SignalsTable hours={hours} eventType={eventType} setEventType={setEventType} />

      {/* P&L / activity by group */}
      <PnlTable
        days={days}
        groupBy={groupBy}
        setGroupBy={v => { setGroupBy(v); setDays(days); }}
      />

      {/* Footer note */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/50 px-4 py-3 text-[11px] text-slate-500">
        <span className="font-semibold text-slate-400">Phase 4</span> — Data persisted to ClickHouse via
        the execution event publisher (direct-write) and NATS consumer.
        Enable with <code className="bg-slate-800 px-1 rounded">CLICKHOUSE_ENABLED=true</code> +
        <code className="bg-slate-800 px-1 rounded ml-1">EVENT_DIRECT_ANALYTICS_WRITE_ENABLED=true</code>.
        Publisher stats update every 10 s; signal table every 30 s.
      </div>
    </div>
  );
}
