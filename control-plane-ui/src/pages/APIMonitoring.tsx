import { useState, useEffect, useCallback, useRef } from 'react';
import { apiService } from '../services/api';
import type { APITransactionSummary, APITransactionStats } from '../types';
import {
  Activity,
  CheckCircle2,
  Loader2,
  RefreshCw,
  TrendingUp,
  AlertTriangle,
  Timer,
  ExternalLink,
  Gauge,
} from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { config } from '../config';
import { observabilityPath } from '../utils/navigation';
import { clsx } from 'clsx';
import { SubNav } from '../components/SubNav';
import { observabilityTabs } from '../components/subNavGroups';

// =============================================================================
// STATS CARD COMPONENT
// =============================================================================

function StatsCard({
  title,
  value,
  subtitle,
  icon: Icon,
  color,
  trend,
}: {
  title: string;
  value: string | number;
  subtitle?: string;
  icon: typeof Activity;
  color: string;
  trend?: { value: number; positive: boolean };
}) {
  return (
    <div className="rounded-lg bg-white dark:bg-neutral-800 p-6 shadow-sm border border-neutral-100 dark:border-neutral-700">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-4">
          <div className={clsx('rounded-lg p-3', color)}>
            <Icon className="h-6 w-6 text-white" />
          </div>
          <div>
            <p className="text-sm font-medium text-neutral-500 dark:text-neutral-400">{title}</p>
            <p className="text-2xl font-bold text-neutral-900 dark:text-white">{value}</p>
            {subtitle && <p className="text-xs text-muted">{subtitle}</p>}
          </div>
        </div>
        {trend && (
          <div
            className={clsx(
              'flex items-center gap-1 text-sm font-medium',
              trend.positive ? 'text-green-600' : 'text-red-600'
            )}
          >
            <TrendingUp className={clsx('h-4 w-4', !trend.positive && 'rotate-180')} />
            {trend.value}%
          </div>
        )}
      </div>
    </div>
  );
}

// =============================================================================
// MAIN COMPONENT
// =============================================================================

export function APIMonitoring() {
  const navigate = useNavigate();
  const [, setTransactions] = useState<APITransactionSummary[]>([]);
  const [stats, setStats] = useState<APITransactionStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [demoMode, setDemoMode] = useState(false);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const mountedRef = useRef(true);

  const fetchData = useCallback(async () => {
    // P1-1: allSettled so one endpoint failing does NOT clobber the other's
    // data. We only update fulfilled slices and preserve prior state on
    // rejection — the UI shows the last good snapshot rather than a blank.
    const [txnResult, statsResult] = await Promise.allSettled([
      apiService.get<{ transactions: APITransactionSummary[]; demo_mode?: boolean }>(
        '/v1/monitoring/transactions'
      ),
      apiService.get<APITransactionStats>('/v1/monitoring/transactions/stats'),
    ]);
    if (!mountedRef.current) return;

    if (txnResult.status === 'fulfilled') {
      setTransactions(txnResult.value.data.transactions);
      setDemoMode(txnResult.value.data.demo_mode === true);
    }
    if (statsResult.status === 'fulfilled') {
      setStats(statsResult.value.data);
    }

    const allFailed = txnResult.status === 'rejected' && statsResult.status === 'rejected';
    if (allFailed) {
      setError('Transaction monitoring is unavailable');
    } else {
      setError(null);
    }
    setLoading(false);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    fetchData();
    return () => {
      mountedRef.current = false;
    };
  }, [fetchData]);

  useEffect(() => {
    if (!autoRefresh) return;
    const interval = setInterval(fetchData, 10000);
    return () => clearInterval(interval);
  }, [autoRefresh, fetchData]);

  if (loading) {
    return (
      <div className="flex items-center justify-center h-64">
        <Loader2 className="h-8 w-8 animate-spin text-blue-500" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Error banner */}
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg px-4 py-3 flex items-center justify-between">
          <span className="text-sm text-red-700 dark:text-red-400">{error}</span>
          <button
            onClick={fetchData}
            className="text-xs font-medium text-red-700 dark:text-red-300 bg-white dark:bg-neutral-800 border border-red-300 dark:border-red-700 rounded-lg px-3 py-1.5 hover:bg-red-50 dark:hover:bg-red-900/30"
          >
            Retry
          </button>
        </div>
      )}

      {/* Demo mode warning */}
      {demoMode && !error && (
        <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg px-4 py-3">
          <p className="text-sm text-amber-700 dark:text-amber-400">
            Showing demo data — real transaction monitoring (OpenSearch) is not connected.
          </p>
        </div>
      )}

      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">API Monitoring</h1>
          <p className="text-neutral-500 dark:text-neutral-400 mt-1">
            Real-time E2E transaction tracing - Gateway → Backend → Response
          </p>
        </div>
        <div className="flex items-center gap-3">
          <button
            onClick={() =>
              navigate(observabilityPath(`${config.services.grafana.url}/d/stoa-gateway-red`))
            }
            className="flex items-center gap-2 bg-orange-500 text-white px-3 py-2 rounded-lg text-sm font-medium hover:bg-orange-600 transition-colors"
          >
            <ExternalLink className="h-4 w-4" />
            Open in Grafana
          </button>
          <button
            onClick={() => setAutoRefresh(!autoRefresh)}
            className={clsx(
              'flex items-center gap-2 px-3 py-2 rounded-lg text-sm font-medium transition-colors',
              autoRefresh
                ? 'bg-green-100 text-green-700 hover:bg-green-200 dark:bg-green-900/30 dark:text-green-400 dark:hover:bg-green-900/50'
                : 'bg-neutral-100 text-neutral-600 hover:bg-neutral-200 dark:bg-neutral-700 dark:text-neutral-300 dark:hover:bg-neutral-600'
            )}
          >
            <Activity className={clsx('h-4 w-4', autoRefresh && 'animate-pulse')} />
            {autoRefresh ? 'Live' : 'Paused'}
          </button>
          <button
            onClick={fetchData}
            className="flex items-center gap-2 px-3 py-2 bg-white dark:bg-neutral-800 border border-neutral-300 dark:border-neutral-600 rounded-lg text-sm font-medium text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      <SubNav tabs={observabilityTabs} />

      {/* Stats Cards */}
      {stats && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
          <StatsCard
            title="Total Requests"
            value={stats.total_requests.toLocaleString()}
            subtitle={`${stats.requests_per_minute.toFixed(1)} req/min`}
            icon={Activity}
            color="bg-blue-500"
          />
          <StatsCard
            title="Success Rate"
            value={
              stats.total_requests > 0
                ? `${((stats.success_count / stats.total_requests) * 100).toFixed(1)}%`
                : '—'
            }
            subtitle={`${stats.success_count.toLocaleString()} successful`}
            icon={CheckCircle2}
            color="bg-green-500"
          />
          <StatsCard
            title="Avg Latency"
            value={`${stats.avg_latency_ms}ms`}
            subtitle={`P95: ${stats.p95_latency_ms}ms | P99: ${stats.p99_latency_ms}ms`}
            icon={Timer}
            color="bg-purple-500"
          />
          <StatsCard
            title="APDEX"
            value="0.91"
            subtitle="Good (T=500ms)"
            icon={Gauge}
            color="bg-indigo-500"
          />
          <StatsCard
            title="Errors"
            value={stats.error_count + stats.timeout_count}
            subtitle={`${stats.error_count} errors, ${stats.timeout_count} timeouts`}
            icon={AlertTriangle}
            color="bg-red-500"
          />
        </div>
      )}
    </div>
  );
}
