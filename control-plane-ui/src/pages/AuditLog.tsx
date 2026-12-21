import { RowAction } from '@stoa/shared/components/RowAction';
import { useState, useEffect, useCallback, useRef, Fragment } from 'react';
import {
  RefreshCw,
  ClipboardList,
  Download,
  Search,
  Filter,
  Shield,
  AlertTriangle,
  User,
  Settings,
  Key,
  Globe,
  ChevronDown,
  ChevronRight,
} from 'lucide-react';
import { useTranslation } from 'react-i18next';
import { useAuth } from '../contexts/AuthContext';
import { apiService } from '../services/api';
import { TransferAuditVerifier } from './TransferAuditVerifier';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import { StatCard } from '@stoa/shared/components/StatCard';
import { EmptyState } from '@stoa/shared/components/EmptyState';

const AUTO_REFRESH_INTERVAL = 30_000;
const MAX_REFRESH_INTERVAL = 300_000;
const ACTIVE_TENANT_KEY = 'stoa-active-tenant';
const PAGE_SIZE = 20;
const LEGACY_ACTION_OPTIONS = ['create', 'update', 'delete', 'deploy', 'login', 'access_denied'];

type AuditAction =
  | 'create'
  | 'update'
  | 'delete'
  | 'deploy'
  | 'login'
  | 'logout'
  | 'access_denied'
  | 'config_change'
  | string;
type AuditStatus = 'success' | 'failure' | 'warning' | string;

interface AuditEntry {
  id: string;
  timestamp: string;
  user_id: string | null;
  user_email: string | null;
  user_display_name?: string | null;
  user_resolved?: boolean;
  action: AuditAction;
  resource_type: string;
  resource_id: string | null;
  resource_name?: string;
  status: AuditStatus;
  details: Record<string, unknown> | null;
  is_synthetic?: boolean;
  client_ip: string | null;
  user_agent: string | null;
  request_id: string | null;
  tenant_id: string;
}

interface AuditFilters {
  action?: string;
  status?: string;
  start_date?: string;
  end_date?: string;
  search?: string;
}

interface AuditBackendMetadata {
  source?: string | null;
  warning?: string | null;
}

interface AuditListResponse extends AuditBackendMetadata {
  entries: AuditEntry[];
  total: number;
  page: number;
  page_size: number;
  has_more: boolean;
}

interface AuditStatsResponse extends AuditBackendMetadata {
  total_events: number;
  success_count: number;
  failed_count: number;
  unique_actors: number;
  by_action: Record<string, number>;
  by_status: Record<string, number>;
  window_start: string;
  window_end: string;
}

interface AuditActionCount {
  action: string;
  count: number;
}

interface AuditActionsResponse extends AuditBackendMetadata {
  actions: AuditActionCount[];
  window_start: string;
  window_end: string;
}

const ACTION_ICONS: Record<string, typeof User> = {
  create: Settings,
  update: Settings,
  delete: AlertTriangle,
  deploy: Globe,
  login: Key,
  logout: Key,
  access_denied: Shield,
  config_change: Settings,
};

const STATUS_STYLES: Record<string, { bg: string; text: string }> = {
  success: {
    bg: 'bg-green-100 dark:bg-green-900/30',
    text: 'text-green-700 dark:text-green-400',
  },
  failure: {
    bg: 'bg-red-100 dark:bg-red-900/30',
    text: 'text-red-700 dark:text-red-400',
  },
  warning: {
    bg: 'bg-yellow-100 dark:bg-yellow-900/30',
    text: 'text-yellow-700 dark:text-yellow-400',
  },
};

function formatTimestamp(ts: string, locale: string): string {
  const d = new Date(ts);
  return d.toLocaleString(locale, {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  });
}

function buildAuditParams(filters: AuditFilters, page?: number): Record<string, string | number> {
  const params: Record<string, string | number> = {};
  if (page !== undefined) {
    params.page = page;
    params.page_size = PAGE_SIZE;
  }
  if (filters.action) params.action = filters.action;
  if (filters.status) params.status = filters.status;
  if (filters.start_date) params.start_date = filters.start_date;
  if (filters.end_date) params.end_date = filters.end_date;
  if (filters.search) params.search = filters.search;
  return params;
}

function formatActionLabel(action: string): string {
  return action.replace(/_/g, ' ').replace(/\b\w/g, (char) => char.toUpperCase());
}

function formatWindowSubtitle(filters: AuditFilters, stats: AuditStatsResponse | null): string {
  if (filters.start_date || filters.end_date) {
    const start = filters.start_date || stats?.window_start?.slice(0, 10) || '...';
    const end = filters.end_date || stats?.window_end?.slice(0, 10) || '...';
    return `Window: ${start} → ${end}`;
  }
  return 'Last 30 days';
}

function formatRelativeTime(value: Date, now = new Date()): string {
  const elapsedSeconds = Math.max(0, Math.floor((now.getTime() - value.getTime()) / 1000));
  if (elapsedSeconds < 60) return 'just now';
  const elapsedMinutes = Math.floor(elapsedSeconds / 60);
  if (elapsedMinutes < 60) {
    return `${elapsedMinutes} min ago`;
  }
  const elapsedHours = Math.floor(elapsedMinutes / 60);
  return `${elapsedHours} hr ago`;
}

function extractAuditNotice(...responses: AuditBackendMetadata[]): AuditBackendMetadata | null {
  return responses.find((response) => response.source || response.warning) || null;
}

export function AuditLog() {
  const { user, isReady, hasRole } = useAuth();
  const { i18n } = useTranslation();
  const locale = i18n.language || i18n.resolvedLanguage || navigator.language || 'en';
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [total, setTotal] = useState(0);
  const [stats, setStats] = useState<AuditStatsResponse | null>(null);
  const [actions, setActions] = useState<AuditActionCount[]>([]);
  const [dataBackendNotice, setDataBackendNotice] = useState<AuditBackendMetadata | null>(null);
  const [actionsBackendNotice, setActionsBackendNotice] = useState<AuditBackendMetadata | null>(
    null
  );
  const [page, setPage] = useState(1);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [filters, setFilters] = useState<AuditFilters>({});
  const [expandedId, setExpandedId] = useState<string | null>(null);
  const [showFilters, setShowFilters] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [showExportMenu, setShowExportMenu] = useState(false);
  const [lastSuccessAt, setLastSuccessAt] = useState<Date | null>(null);
  const [currentInterval, setCurrentInterval] = useState(AUTO_REFRESH_INTERVAL);

  const isAuditAdmin = hasRole('cpi-admin') || hasRole('tenant-admin');
  const tenantId = localStorage.getItem(ACTIVE_TENANT_KEY) || user?.tenant_id || 'default';

  const mountedRef = useRef(true);
  const requestIdRef = useRef(0);

  const loadData = useCallback(async () => {
    const requestId = ++requestIdRef.current;
    const isCurrent = () => mountedRef.current && requestId === requestIdRef.current;

    try {
      const listParams = buildAuditParams(filters, page);
      const statsParams = buildAuditParams(filters);
      const [{ data }, statsResponse] = await Promise.all([
        apiService.get<AuditListResponse>(`/v1/audit/${tenantId}`, { params: listParams }),
        apiService.get<AuditStatsResponse>(`/v1/audit/${tenantId}/stats`, {
          params: statsParams,
        }),
      ]);

      if (!isCurrent()) return;
      setEntries(data.entries || []);
      setTotal(data.total || 0);
      setStats(statsResponse.data || null);
      setDataBackendNotice(extractAuditNotice(data, statsResponse.data));
      setError(null);
      setLastSuccessAt(new Date());
      setCurrentInterval(AUTO_REFRESH_INTERVAL);
    } catch (err: unknown) {
      if (!isCurrent()) return;
      const axiosErr = err as { response?: { data?: { detail?: string } } };
      setError(axiosErr.response?.data?.detail || 'Failed to load audit log');
      setEntries([]);
      setTotal(0);
      setStats(null);
      setDataBackendNotice(null);
      setCurrentInterval((interval) => Math.min(interval * 2, MAX_REFRESH_INTERVAL));
    } finally {
      if (isCurrent()) setLoading(false);
    }
  }, [tenantId, page, filters]);

  const loadActions = useCallback(async () => {
    try {
      const { data } = await apiService.get<AuditActionsResponse>(`/v1/audit/${tenantId}/actions`);
      if (!mountedRef.current) return;
      const sortedActions = [...(data.actions || [])]
        .sort((a, b) => b.count - a.count)
        .slice(0, 100);
      setActions(sortedActions);
      setActionsBackendNotice(extractAuditNotice(data));
    } catch {
      if (mountedRef.current) {
        setActions([]);
        setActionsBackendNotice(null);
      }
    }
  }, [tenantId]);

  useEffect(() => {
    mountedRef.current = true;
    if (isReady) {
      loadData();
      loadActions();
    }
    return () => {
      mountedRef.current = false;
    };
  }, [isReady, loadData, loadActions]);

  useEffect(() => {
    if (!isReady) return;
    const interval = setInterval(loadData, currentInterval);
    return () => clearInterval(interval);
  }, [isReady, loadData, currentInterval]);

  const handleExport = async (format: 'csv' | 'json') => {
    setExporting(true);
    setShowExportMenu(false);
    try {
      const { data } = await apiService.get<string>(`/v1/audit/${tenantId}/export/${format}`, {
        params: buildAuditParams(filters),
      });
      const blob = new Blob([typeof data === 'string' ? data : JSON.stringify(data, null, 2)], {
        type: format === 'csv' ? 'text/csv' : 'application/json',
      });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `audit-log-${tenantId}-${new Date().toISOString().slice(0, 10)}.${format}`;
      a.click();
      URL.revokeObjectURL(url);
      setExportError(null);
    } catch {
      setExportError(`Failed to export as ${format.toUpperCase()}`);
    } finally {
      setExporting(false);
    }
  };

  const totalPages = Math.ceil(total / PAGE_SIZE);

  const successCount = stats?.success_count ?? entries.filter((e) => e.status === 'success').length;
  const failureCount = stats?.failed_count ?? entries.filter((e) => e.status === 'failure').length;
  const uniqueActors =
    stats?.unique_actors ??
    new Set(entries.map((e) => e.user_email || e.user_id).filter(Boolean)).size;
  const totalEvents = stats?.total_events ?? total;
  const statWindowSubtitle = formatWindowSubtitle(filters, stats);
  const actionOptions =
    actions.length > 0 ? actions : LEGACY_ACTION_OPTIONS.map((action) => ({ action, count: 0 }));
  const retrySeconds = Math.ceil(currentInterval / 1000);
  const backendNotice = dataBackendNotice || actionsBackendNotice;
  const backendWarning = backendNotice?.warning || 'Audit backend unavailable';

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">Audit Log</h1>
          <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
            Track platform actions, configuration changes, and access events for{' '}
            <span className="inline-flex items-center px-2 py-0.5 rounded-md text-xs font-medium bg-blue-100 text-blue-800 dark:bg-blue-900/30 dark:text-blue-300">
              {tenantId}
            </span>
          </p>
        </div>
        <div className="flex items-center gap-2">
          {isAuditAdmin && (
            <div className="relative flex" data-testid="audit-export-split">
              <button
                onClick={() => handleExport('csv')}
                disabled={exporting}
                className="flex items-center gap-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 px-3 py-2 rounded-l-lg text-sm hover:bg-neutral-50 dark:hover:bg-neutral-700 disabled:opacity-50"
              >
                <Download className="h-4 w-4" />
                Export CSV
              </button>
              <button
                type="button"
                aria-label="Export options"
                aria-expanded={showExportMenu}
                onClick={() => setShowExportMenu((open) => !open)}
                disabled={exporting}
                className="border-y border-r border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 px-2 py-2 rounded-r-lg text-sm hover:bg-neutral-50 dark:hover:bg-neutral-700 disabled:opacity-50"
              >
                <ChevronDown className="h-4 w-4" />
              </button>
              {showExportMenu && (
                <div
                  data-testid="audit-export-menu"
                  className="absolute right-0 top-full z-20 mt-1 w-36 rounded-lg border border-neutral-200 dark:border-neutral-700 bg-white dark:bg-neutral-800 shadow-lg"
                >
                  <button
                    type="button"
                    onClick={() => handleExport('csv')}
                    className="block w-full px-3 py-2 text-left text-sm text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700"
                  >
                    Export CSV
                  </button>
                  <button
                    type="button"
                    onClick={() => handleExport('json')}
                    className="block w-full px-3 py-2 text-left text-sm text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700"
                  >
                    Export JSON
                  </button>
                </div>
              )}
            </div>
          )}
          <button
            onClick={loadData}
            className="flex items-center gap-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 px-3 py-2 rounded-lg text-sm hover:bg-neutral-50 dark:hover:bg-neutral-700"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      <div
        className="text-xs text-neutral-500 dark:text-neutral-400"
        data-testid="audit-refresh-status"
      >
        {lastSuccessAt
          ? `Last refreshed ${formatRelativeTime(lastSuccessAt)}`
          : 'Last refreshed pending'}
      </div>

      {isAuditAdmin && <TransferAuditVerifier key={tenantId} />}

      {/* Error banners */}
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg flex items-center justify-between">
          <div className="text-sm">
            <div className="font-medium">Refresh failed — retrying in {retrySeconds}s</div>
            <div>{error}</div>
          </div>
          <button
            type="button"
            aria-label="Dismiss refresh error"
            onClick={() => setError(null)}
            className="text-red-500 hover:text-red-700 dark:hover:text-red-300"
          >
            &times;
          </button>
        </div>
      )}

      {exportError && (
        <div
          role="alert"
          data-testid="audit-export-error"
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg flex items-center justify-between"
        >
          <div className="text-sm">{exportError}</div>
          <button
            type="button"
            aria-label="Dismiss export error"
            onClick={() => setExportError(null)}
            className="text-red-500 hover:text-red-700 dark:hover:text-red-300"
          >
            &times;
          </button>
        </div>
      )}

      {backendNotice && (
        <div
          data-testid="audit-backend-warning"
          className="rounded-lg border border-amber-200 bg-amber-50 px-4 py-3 text-sm text-amber-800 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-300"
        >
          <div className="font-medium">{backendWarning}</div>
          {backendNotice.source && <div className="mt-1">Source: {backendNotice.source}</div>}
        </div>
      )}

      {loading && entries.length === 0 ? (
        <div className="space-y-6">
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            {[1, 2, 3, 4].map((i) => (
              <CardSkeleton key={i} className="h-24" />
            ))}
          </div>
          <CardSkeleton className="h-96" />
        </div>
      ) : (
        <>
          {/* KPI Row */}
          <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
            <StatCard
              label="Total Events"
              value={totalEvents.toLocaleString()}
              icon={ClipboardList}
              colorClass="text-blue-600"
              subtitle={statWindowSubtitle}
            />
            <StatCard
              label="Successful"
              value={successCount}
              icon={Settings}
              colorClass="text-green-600"
              subtitle={statWindowSubtitle}
            />
            <StatCard
              label="Failed"
              value={failureCount}
              icon={AlertTriangle}
              colorClass={failureCount > 0 ? 'text-red-600' : 'text-green-600'}
              subtitle={statWindowSubtitle}
            />
            <StatCard
              label="Unique Actors"
              value={uniqueActors}
              icon={User}
              colorClass="text-blue-600"
              subtitle={statWindowSubtitle}
            />
          </div>

          {/* Filter Bar */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-4">
            <div className="flex items-center gap-3">
              {/* Search */}
              <div className="flex-1 relative">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-muted" />
                <input
                  aria-label="Search by actor, resource, or details..."
                  type="text"
                  placeholder="Search by actor, resource, or details..."
                  value={filters.search || ''}
                  onChange={(e) => {
                    setFilters((f) => ({ ...f, search: e.target.value || undefined }));
                    setPage(1);
                  }}
                  className="w-full pl-10 pr-4 py-2 text-sm border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-700 text-neutral-900 dark:text-white rounded-lg focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>

              {/* Toggle filters */}
              <button
                onClick={() => setShowFilters(!showFilters)}
                className={`flex items-center gap-2 px-3 py-2 text-sm border rounded-lg ${
                  showFilters
                    ? 'border-blue-500 text-blue-600 bg-blue-50 dark:bg-blue-900/20'
                    : 'border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 hover:bg-neutral-50 dark:hover:bg-neutral-700'
                }`}
              >
                <Filter className="h-4 w-4" />
                Filters
              </button>
            </div>

            {/* Expanded filters */}
            {showFilters && (
              <div className="flex items-center gap-3 mt-3 pt-3 border-t border-neutral-100 dark:border-neutral-700">
                <select
                  aria-label="Action"
                  value={filters.action || ''}
                  onChange={(e) => {
                    setFilters((f) => ({ ...f, action: e.target.value || undefined }));
                    setPage(1);
                  }}
                  className="text-sm border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-700 text-neutral-700 dark:text-neutral-300 rounded-lg px-3 py-2"
                >
                  <option value="">All actions</option>
                  {actionOptions.map(({ action, count }) => (
                    <option key={action} value={action}>
                      {formatActionLabel(action)}
                      {count > 0 ? ` (${count})` : ''}
                    </option>
                  ))}
                </select>
                <select
                  aria-label="Status"
                  value={filters.status || ''}
                  onChange={(e) => {
                    setFilters((f) => ({ ...f, status: e.target.value || undefined }));
                    setPage(1);
                  }}
                  className="text-sm border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-700 text-neutral-700 dark:text-neutral-300 rounded-lg px-3 py-2"
                >
                  <option value="">All Statuses</option>
                  <option value="success">Success</option>
                  <option value="failure">Failure</option>
                  <option value="warning">Warning</option>
                </select>
                <input
                  aria-label="Start date"
                  type="date"
                  value={filters.start_date || ''}
                  onChange={(e) => {
                    setFilters((f) => ({ ...f, start_date: e.target.value || undefined }));
                    setPage(1);
                  }}
                  className="text-sm border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-700 text-neutral-700 dark:text-neutral-300 rounded-lg px-3 py-2"
                />
                <span className="text-xs text-muted">to</span>
                <input
                  aria-label="End date"
                  type="date"
                  value={filters.end_date || ''}
                  onChange={(e) => {
                    setFilters((f) => ({ ...f, end_date: e.target.value || undefined }));
                    setPage(1);
                  }}
                  className="text-sm border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-700 text-neutral-700 dark:text-neutral-300 rounded-lg px-3 py-2"
                />
                <button
                  onClick={() => {
                    setFilters({});
                    setPage(1);
                  }}
                  className="text-xs text-blue-600 dark:text-blue-400 hover:underline"
                >
                  Clear
                </button>
              </div>
            )}
          </div>

          {/* Audit Log Table */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg shadow overflow-hidden">
            {entries.length > 0 ? (
              <>
                <div className="overflow-x-auto">
                  <table className="w-full text-sm">
                    <thead>
                      <tr className="text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase border-b border-neutral-100 dark:border-neutral-700">
                        <th className="px-4 py-3 w-8" />
                        <th className="px-4 py-3">Timestamp</th>
                        <th className="px-4 py-3">Actor</th>
                        <th className="px-4 py-3">Action</th>
                        <th className="px-4 py-3">Resource</th>
                        <th className="px-4 py-3 text-center">Status</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-neutral-50 dark:divide-neutral-700">
                      {entries.map((entry) => {
                        const ActionIcon = ACTION_ICONS[entry.action] || Settings;
                        const statusStyle = STATUS_STYLES[entry.status] || STATUS_STYLES.success;
                        const isExpanded = expandedId === entry.id;

                        return (
                          <Fragment key={entry.id}>
                            <tr
                              className="hover:bg-neutral-50 dark:hover:bg-neutral-750 cursor-pointer"
                              onClick={() => setExpandedId(isExpanded ? null : entry.id)}
                            >
                              <td className="px-4 py-3">
                                {isExpanded ? (
                                  <ChevronDown className="h-4 w-4 text-muted" />
                                ) : (
                                  <ChevronRight className="h-4 w-4 text-muted" />
                                )}
                              </td>
                              <td className="px-4 py-3 text-xs text-neutral-600 dark:text-neutral-400 whitespace-nowrap">
                                <RowAction
                                  onActivate={() => setExpandedId(isExpanded ? null : entry.id)}
                                  aria-expanded={isExpanded}
                                >
                                  {formatTimestamp(entry.timestamp, locale)}
                                </RowAction>
                              </td>
                              <td className="px-4 py-3">
                                <div className="flex items-center gap-2">
                                  <User className="h-3.5 w-3.5 text-muted" />
                                  {entry.user_email ? (
                                    <span className="text-neutral-900 dark:text-white">
                                      {entry.user_email}
                                    </span>
                                  ) : entry.user_display_name ? (
                                    <span className="text-neutral-900 dark:text-white">
                                      {entry.user_display_name}
                                    </span>
                                  ) : entry.user_id ? (
                                    <>
                                      <span className="text-neutral-900 dark:text-white">
                                        {entry.user_id}
                                      </span>
                                      <span
                                        data-testid="actor-unresolved-badge"
                                        className="rounded bg-neutral-100 px-1.5 py-0.5 text-[10px] font-medium text-neutral-500 dark:bg-neutral-700 dark:text-neutral-300"
                                      >
                                        unresolved
                                      </span>
                                    </>
                                  ) : (
                                    <span className="text-neutral-900 dark:text-white">system</span>
                                  )}
                                </div>
                              </td>
                              <td className="px-4 py-3">
                                <div className="flex items-center gap-2">
                                  <ActionIcon className="h-3.5 w-3.5 text-muted" />
                                  <span className="text-neutral-700 dark:text-neutral-300 capitalize">
                                    {entry.action.replace(/_/g, ' ')}
                                  </span>
                                  {entry.is_synthetic && (
                                    <span
                                      data-testid="audit-synthetic-badge"
                                      title="Synthetic seed event"
                                      className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium uppercase text-amber-800 dark:bg-amber-900/40 dark:text-amber-200"
                                    >
                                      synthetic
                                    </span>
                                  )}
                                </div>
                              </td>
                              <td className="px-4 py-3">
                                <span className="font-mono text-xs text-neutral-700 dark:text-neutral-300">
                                  {entry.resource_type}/{entry.resource_name || entry.resource_id}
                                </span>
                              </td>
                              <td className="px-4 py-3 text-center">
                                <span
                                  className={`inline-flex px-2 py-0.5 rounded text-xs font-medium ${statusStyle.bg} ${statusStyle.text}`}
                                >
                                  {entry.status}
                                </span>
                              </td>
                            </tr>
                            {isExpanded && (
                              <tr>
                                <td
                                  colSpan={6}
                                  className="px-8 py-4 bg-neutral-50 dark:bg-neutral-850 border-b border-neutral-100 dark:border-neutral-700"
                                >
                                  <div className="grid grid-cols-2 gap-4 text-sm">
                                    <div>
                                      <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
                                        Details
                                      </span>
                                      <p className="mt-1 text-neutral-700 dark:text-neutral-300">
                                        {entry.details
                                          ? JSON.stringify(entry.details, null, 2)
                                          : 'No additional details'}
                                      </p>
                                    </div>
                                    <div className="space-y-2">
                                      <div>
                                        <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
                                          Resource ID
                                        </span>
                                        <p className="mt-1 font-mono text-xs text-neutral-700 dark:text-neutral-300">
                                          {entry.resource_id}
                                        </p>
                                      </div>
                                      {entry.client_ip && (
                                        <div>
                                          <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
                                            IP Address
                                          </span>
                                          <p className="mt-1 font-mono text-xs text-neutral-700 dark:text-neutral-300">
                                            {entry.client_ip}
                                          </p>
                                        </div>
                                      )}
                                      {entry.request_id && (
                                        <div>
                                          <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
                                            Request ID
                                          </span>
                                          <p className="mt-1 font-mono text-xs text-neutral-700 dark:text-neutral-300">
                                            {entry.request_id}
                                          </p>
                                        </div>
                                      )}
                                    </div>
                                  </div>
                                </td>
                              </tr>
                            )}
                          </Fragment>
                        );
                      })}
                    </tbody>
                  </table>
                </div>

                {/* Pagination */}
                {totalPages > 1 && (
                  <div className="flex items-center justify-between px-4 py-3 border-t border-neutral-100 dark:border-neutral-700">
                    <span className="text-xs text-neutral-500 dark:text-neutral-400">
                      Showing {(page - 1) * PAGE_SIZE + 1}–{Math.min(page * PAGE_SIZE, total)} of{' '}
                      {total}
                    </span>
                    <div className="flex items-center gap-2">
                      <button
                        onClick={() => setPage((p) => Math.max(1, p - 1))}
                        disabled={page === 1}
                        className="px-3 py-1 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg disabled:opacity-50 hover:bg-neutral-50 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-300"
                      >
                        Previous
                      </button>
                      <span className="text-sm text-neutral-700 dark:text-neutral-300">
                        {page} / {totalPages}
                      </span>
                      <button
                        onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                        disabled={page === totalPages}
                        className="px-3 py-1 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg disabled:opacity-50 hover:bg-neutral-50 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-300"
                      >
                        Next
                      </button>
                    </div>
                  </div>
                )}
              </>
            ) : (
              <EmptyState
                title="No audit entries"
                description={
                  Object.keys(filters).length > 0
                    ? 'No entries match the current filters. Try adjusting your search criteria.'
                    : 'Audit events will appear here once platform actions are performed.'
                }
                illustration={<ClipboardList className="h-12 w-12" />}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}

export default AuditLog;
