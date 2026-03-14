'use client';

import Link from 'next/link';
import {
  CheckCircle,
  XCircle,
  AlertTriangle,
  Clock,
  Activity,
  Zap,
  Database,
  Radio,
} from 'lucide-react';
import { useQuery } from '@tanstack/react-query';
import { useHealth } from '@/hooks/use-health';
import { useAlerts } from '@/hooks/use-alerts';
import { apiFetch } from '@/lib/api';
import { formatDateTime } from '@/lib/formatters';
import { cn } from '@/lib/utils';

function Skeleton({ className }: { className?: string }) {
  return (
    <div className={cn('animate-pulse rounded bg-slate-800', className)} />
  );
}

function StatusIcon({ status }: { status: string }) {
  switch (status.toLowerCase()) {
    case 'healthy':
    case 'ok':
    case 'up':
      return <CheckCircle className="h-4 w-4 text-emerald-400" />;
    case 'degraded':
    case 'warning':
      return <AlertTriangle className="h-4 w-4 text-yellow-400" />;
    case 'unhealthy':
    case 'down':
    case 'error':
      return <XCircle className="h-4 w-4 text-red-400" />;
    default:
      return <Clock className="h-4 w-4 text-slate-400" />;
  }
}

function statusBadgeClass(status: string): string {
  switch (status.toLowerCase()) {
    case 'healthy':
    case 'ok':
    case 'up':
      return 'bg-emerald-500/20 text-emerald-400';
    case 'degraded':
    case 'warning':
      return 'bg-yellow-500/20 text-yellow-400';
    case 'unhealthy':
    case 'down':
    case 'error':
      return 'bg-red-500/20 text-red-400';
    default:
      return 'bg-slate-700 text-slate-400';
  }
}

function alertLevelBadgeClass(level: string): string {
  switch (level.toLowerCase()) {
    case 'info':
      return 'bg-blue-500/20 text-blue-400';
    case 'warning':
      return 'bg-yellow-500/20 text-yellow-400';
    case 'critical':
      return 'bg-orange-500/20 text-orange-400';
    case 'emergency':
      return 'bg-red-500/20 text-red-400';
    default:
      return 'bg-slate-700 text-slate-400';
  }
}

// ─── Execution Pipeline Card ──────────────────────────────────────────────────

interface ExecStats {
  publisher: {
    running: boolean;
    nats_connected: boolean;
    published: number;
    dropped: number;
    errors: number;
    subjects: Record<string, number>;
    analytics_sink: { started: boolean; written: number; errors: number; database: string };
  };
  consumer: { running: boolean; source: string; consumed: number; errors: number };
}

function ExecPipelineCard() {
  const { data, isLoading } = useQuery<ExecStats>({
    queryKey: ['exec-stats-monitor'],
    queryFn: () => apiFetch('/analytics/exec/stats'),
    refetchInterval: 15_000,
  });

  const p = data?.publisher;
  const c = data?.consumer;
  const sink = p?.analytics_sink;

  const totalSubjects = p?.subjects ? Object.values(p.subjects).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
      <div className="mb-4 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Zap className="h-5 w-5 text-amber-400" />
          <h3 className="text-lg font-semibold text-slate-200">Execution Pipeline</h3>
        </div>
        <Link
          href="/analytics/execution"
          className="rounded-lg border border-slate-700 px-3 py-1 text-xs text-slate-400 hover:text-slate-200 hover:bg-slate-800 transition-colors"
        >
          Full Report →
        </Link>
      </div>

      {isLoading ? (
        <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
          {Array.from({ length: 4 }).map((_, i) => (
            <div key={i} className="animate-pulse rounded-lg bg-slate-800 h-16" />
          ))}
        </div>
      ) : !data ? (
        <p className="text-sm text-slate-500">Pipeline stats unavailable — backend may not have ClickHouse enabled.</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 mb-4">
            {/* Publisher status */}
            <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2.5">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] text-slate-500">Publisher</span>
                <span className={cn('h-2 w-2 rounded-full', p?.running ? 'bg-emerald-400' : 'bg-slate-600')} />
              </div>
              <p className="text-base font-bold text-slate-100">{p?.running ? 'Running' : 'Stopped'}</p>
              <p className="text-[10px] text-slate-500 mt-0.5">{p?.published.toLocaleString()} events out</p>
            </div>

            {/* NATS */}
            <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2.5">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] text-slate-500">NATS</span>
                <Radio className={cn('h-3 w-3', p?.nats_connected ? 'text-emerald-400' : 'text-slate-600')} />
              </div>
              <p className="text-base font-bold text-slate-100">{p?.nats_connected ? 'Connected' : 'Offline'}</p>
              <p className="text-[10px] text-slate-500 mt-0.5">{totalSubjects.toLocaleString()} total published</p>
            </div>

            {/* ClickHouse */}
            <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2.5">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] text-slate-500">ClickHouse</span>
                <Database className={cn('h-3 w-3', sink?.started ? 'text-blue-400' : 'text-slate-600')} />
              </div>
              <p className="text-base font-bold text-slate-100">{(sink?.written ?? 0).toLocaleString()}</p>
              <p className="text-[10px] text-slate-500 mt-0.5">rows written · {sink?.database}</p>
            </div>

            {/* Consumer */}
            <div className="rounded-lg border border-slate-800 bg-slate-950 px-3 py-2.5">
              <div className="flex items-center justify-between mb-1">
                <span className="text-[11px] text-slate-500">Consumer</span>
                <span className={cn('h-2 w-2 rounded-full', c?.running ? 'bg-emerald-400' : 'bg-slate-600')} />
              </div>
              <p className="text-base font-bold text-slate-100">{(c?.consumed ?? 0).toLocaleString()}</p>
              <p className="text-[10px] text-slate-500 mt-0.5">{c?.source?.toUpperCase() || 'n/a'} consumed</p>
            </div>
          </div>

          {/* Subject breakdown */}
          {p?.subjects && Object.keys(p.subjects).length > 0 && (
            <div className="space-y-1">
              {Object.entries(p.subjects).map(([subj, count]) => {
                const max = Math.max(...Object.values(p.subjects));
                return (
                  <div key={subj} className="flex items-center gap-2 text-[11px]">
                    <span className="text-emerald-400 font-mono w-48 shrink-0 truncate">{subj}</span>
                    <div className="flex-1 bg-slate-800 rounded-full h-1">
                      <div
                        className="bg-emerald-500 h-1 rounded-full transition-all"
                        style={{ width: `${Math.min(100, (count / max) * 100)}%` }}
                      />
                    </div>
                    <span className="text-slate-400 w-14 text-right tabular-nums">{count.toLocaleString()}</span>
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}

// ─── Page ─────────────────────────────────────────────────────────────────────

export default function MonitoringPage() {
  const { data: health, isLoading: healthLoading, error: healthError } = useHealth();
  const { data: alerts, isLoading: alertsLoading, error: alertsError } = useAlerts();

  const components = health?.components
    ? Object.entries(health.components)
    : [];

  return (
    <div className="space-y-6">
      <div>
        <h2 className="text-2xl font-bold text-slate-100">
          Monitoring
        </h2>
        <p className="mt-1 text-sm text-slate-400">
          System health and alert feed
        </p>
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {/* System Health Panel */}
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="mb-4 flex items-center justify-between">
            <div className="flex items-center gap-2">
              <Activity className="h-5 w-5 text-slate-400" />
              <h3 className="text-lg font-semibold text-slate-200">
                System Health
              </h3>
            </div>
            {health && (
              <span
                className={cn(
                  'rounded-full px-3 py-1 text-xs font-medium',
                  statusBadgeClass(health.overall_status)
                )}
              >
                {health.overall_status.toUpperCase()}
              </span>
            )}
          </div>

          {healthLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-14 w-full rounded-lg" />
              ))}
            </div>
          ) : healthError ? (
            <p className="text-sm text-red-400">
              Failed to load health data. Backend may be offline.
            </p>
          ) : components.length === 0 ? (
            <p className="text-sm text-slate-500">No component data</p>
          ) : (
            <div className="space-y-2">
              {components.map(([key, comp]) => (
                <div
                  key={key}
                  className="flex items-center justify-between rounded-lg border border-slate-800 bg-slate-950 px-4 py-3"
                >
                  <div className="flex items-center gap-3">
                    <StatusIcon status={comp.status} />
                    <div>
                      <p className="text-sm font-medium text-slate-200">
                        {comp.name}
                      </p>
                      <p className="text-xs text-slate-500">{comp.message}</p>
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    {comp.latency_ms !== null && (
                      <span className="text-xs text-slate-400">
                        {comp.latency_ms}ms
                      </span>
                    )}
                    <span
                      className={cn(
                        'rounded px-2 py-0.5 text-xs font-medium',
                        statusBadgeClass(comp.status)
                      )}
                    >
                      {comp.status.toUpperCase()}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}

          {health?.checked_at && (
            <p className="mt-3 text-xs text-slate-600">
              Last checked: {formatDateTime(health.checked_at)}
            </p>
          )}
        </div>

        {/* Alert Feed */}
        <div className="rounded-xl border border-slate-800 bg-slate-900 p-5">
          <div className="mb-4 flex items-center gap-2">
            <AlertTriangle className="h-5 w-5 text-slate-400" />
            <h3 className="text-lg font-semibold text-slate-200">
              Alert Feed
            </h3>
          </div>

          {alertsLoading ? (
            <div className="space-y-3">
              {Array.from({ length: 5 }).map((_, i) => (
                <Skeleton key={i} className="h-16 w-full rounded-lg" />
              ))}
            </div>
          ) : alertsError ? (
            <p className="text-sm text-red-400">
              Failed to load alerts. Backend may be offline.
            </p>
          ) : !alerts || alerts.length === 0 ? (
            <div className="flex h-48 items-center justify-center">
              <p className="text-sm text-slate-500">No alerts</p>
            </div>
          ) : (
            <div className="max-h-[600px] space-y-2 overflow-y-auto">
              {alerts.map((alert) => (
                <div
                  key={alert.alert_id}
                  className={cn(
                    'rounded-lg border bg-slate-950 px-4 py-3',
                    alert.acknowledged
                      ? 'border-slate-800'
                      : 'border-slate-700'
                  )}
                >
                  <div className="flex items-start justify-between">
                    <div className="flex-1">
                      <div className="flex items-center gap-2">
                        <span
                          className={cn(
                            'rounded px-2 py-0.5 text-xs font-medium',
                            alertLevelBadgeClass(alert.level)
                          )}
                        >
                          {alert.level.toUpperCase()}
                        </span>
                        <h4 className="text-sm font-medium text-slate-200">
                          {alert.title}
                        </h4>
                      </div>
                      <p className="mt-1 text-xs text-slate-400">
                        {alert.message}
                      </p>
                    </div>
                    {alert.acknowledged && (
                      <CheckCircle className="ml-2 h-4 w-4 shrink-0 text-slate-600" />
                    )}
                  </div>
                  <div className="mt-2 flex items-center gap-3 text-xs text-slate-600">
                    <span>{alert.source}</span>
                    <span>{formatDateTime(alert.timestamp)}</span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Execution Pipeline — Phase 3/4 visibility */}
      <ExecPipelineCard />
    </div>
  );
}
