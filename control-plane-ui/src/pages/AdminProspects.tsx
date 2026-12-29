import { RowAction } from '@stoa/shared/components/RowAction';
import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
/**
 * Admin Prospects Dashboard (CAB-911)
 *
 * Conversion cockpit for tracking prospects during the Feb 26 demo.
 * Shows metrics, filterable table, and detail modal with timeline.
 */
import { useState, useCallback, useEffect } from 'react';
import { useAuth } from '../contexts/AuthContext';
import { useDebounce } from '../hooks/useDebounce';
import {
  useProspects,
  useProspectsMetrics,
  useProspectDetail,
  useExportProspectsCSV,
  useRefreshProspects,
} from '../hooks/useProspects';
import type {
  ProspectSummary,
  ProspectDetail,
  ProspectsMetricsResponse,
  ProspectStatus,
  ProspectsFilters,
} from '../types';
import {
  Users,
  TrendingUp,
  Clock,
  Star,
  Download,
  RefreshCw,
  X,
  ChevronLeft,
  ChevronRight,
  AlertTriangle,
  Activity,
  Eye,
  MousePointerClick,
} from 'lucide-react';

const PAGE_SIZE = 25;

// Status badge colors
const statusColors: Record<ProspectStatus, { bg: string; text: string; dot: string }> = {
  converted: {
    bg: 'bg-green-100 dark:bg-green-900/30',
    text: 'text-green-800 dark:text-green-400',
    dot: 'bg-green-500',
  },
  opened: {
    bg: 'bg-blue-100 dark:bg-blue-900/30',
    text: 'text-blue-800 dark:text-blue-400',
    dot: 'bg-blue-500',
  },
  pending: {
    bg: 'bg-neutral-100 dark:bg-neutral-700',
    text: 'text-neutral-800 dark:text-neutral-300',
    dot: 'bg-neutral-400',
  },
  expired: {
    bg: 'bg-red-100 dark:bg-red-900/30',
    text: 'text-red-800 dark:text-red-400',
    dot: 'bg-red-400',
  },
};

// NPS category colors
const npsColors = {
  promoter: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
  passive: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
  detractor: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
};

// Format seconds to human readable
function formatDuration(seconds: number | undefined | null): string {
  if (seconds === undefined || seconds === null) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${Math.round(seconds / 60)}m`;
  return `${Math.round(seconds / 3600)}h`;
}

// Format date to locale string
function formatDate(date: string | undefined | null): string {
  if (!date) return '—';
  return new Date(date).toLocaleDateString('fr-FR', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

export function AdminProspects() {
  const { hasRole } = useAuth();

  // State
  const [filters, setFilters] = useState<ProspectsFilters>({});
  const [page, setPage] = useState(1);
  const [selectedProspectId, setSelectedProspectId] = useState<string | null>(null);
  const [companySearch, setCompanySearch] = useState('');

  const debouncedCompany = useDebounce(companySearch, 300);

  // Queries
  const {
    data: prospectsData,
    isLoading: prospectsLoading,
    error: prospectsError,
  } = useProspects(
    { ...filters, company: debouncedCompany || undefined, page, limit: PAGE_SIZE },
    { enabled: hasRole('cpi-admin') }
  );

  const {
    data: metrics,
    isLoading: metricsLoading,
    error: metricsError,
  } = useProspectsMetrics(
    { date_from: filters.date_from, date_to: filters.date_to },
    { enabled: hasRole('cpi-admin') }
  );

  const { data: selectedProspect, isLoading: detailLoading } = useProspectDetail(
    selectedProspectId,
    { enabled: !!selectedProspectId }
  );

  const exportMutation = useExportProspectsCSV();
  const { refresh } = useRefreshProspects();

  // Reset page when filters change
  useEffect(() => {
    setPage(1);
  }, [filters, debouncedCompany]);

  const totalPages = Math.max(1, Math.ceil((prospectsData?.meta.total ?? 0) / PAGE_SIZE));
  useEffect(() => {
    if (prospectsData && page > totalPages) setPage(totalPages);
  }, [prospectsData, page, totalPages]);

  // Handlers
  const handleStatusFilter = useCallback((status: ProspectStatus | '') => {
    setFilters((prev) => ({ ...prev, status: status || undefined }));
  }, []);

  const handleExport = useCallback(() => {
    exportMutation.mutate({ ...filters, company: debouncedCompany || undefined });
  }, [exportMutation, filters, debouncedCompany]);

  // RBAC check
  if (!hasRole('cpi-admin')) {
    return (
      <div className="min-h-screen flex items-center justify-center">
        <div className="text-center">
          <AlertTriangle className="h-12 w-12 text-red-500 mx-auto mb-4" />
          <h1 className="text-xl font-semibold text-neutral-900 dark:text-white mb-2">
            Access Denied
          </h1>
          <p className="text-neutral-600 dark:text-neutral-400">
            Platform admin role required to view this page.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-neutral-50 dark:bg-neutral-900 p-6">
      <div className="max-w-7xl mx-auto space-y-6">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div>
            <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">
              Prospects Dashboard
            </h1>
            <p className="text-neutral-500 dark:text-neutral-400 mt-1">
              Conversion tracking for demo prospects
            </p>
          </div>
          <div className="flex items-center gap-3">
            <button
              onClick={() => refresh()}
              className="flex items-center gap-2 px-3 py-2 text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
            >
              <RefreshCw className="h-4 w-4" />
              Refresh
            </button>
            <button
              onClick={handleExport}
              disabled={exportMutation.isPending}
              className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors"
            >
              <Download className="h-4 w-4" />
              {exportMutation.isPending ? 'Exporting...' : 'Export CSV'}
            </button>
          </div>
        </div>

        {/* Metrics Header */}
        <MetricsHeader metrics={metricsError ? undefined : metrics} isLoading={metricsLoading} />

        {/* Filters */}
        <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-neutral-200 dark:border-neutral-700 p-4">
          <div className="flex flex-wrap items-center gap-4">
            <div className="flex-1 min-w-[200px]">
              <input
                aria-label="Search by company..."
                type="text"
                placeholder="Search by company..."
                value={companySearch}
                onChange={(e) => setCompanySearch(e.target.value)}
                className="w-full px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 dark:text-white dark:placeholder-neutral-400 focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              />
            </div>
            <select
              aria-label="Status"
              value={filters.status || ''}
              onChange={(e) => handleStatusFilter(e.target.value as ProspectStatus | '')}
              className="px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            >
              <option value="">All Statuses</option>
              <option value="pending">Pending</option>
              <option value="opened">Opened</option>
              <option value="converted">Converted</option>
              <option value="expired">Expired</option>
            </select>
            <span className="text-sm text-neutral-500 dark:text-neutral-400">
              {prospectsError ? '—' : (prospectsData?.meta.total ?? '—')} prospects
            </span>
          </div>
        </div>

        {/* Table */}
        <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-neutral-200 dark:border-neutral-700 overflow-hidden">
          {prospectsLoading ? (
            <div className="p-8 text-center">
              <RefreshCw className="h-8 w-8 animate-spin text-blue-600 mx-auto" />
              <p className="mt-2 text-neutral-500 dark:text-neutral-400">Loading prospects...</p>
            </div>
          ) : prospectsError ? (
            <div className="p-8 text-center">
              <AlertTriangle className="h-8 w-8 text-red-500 mx-auto" />
              <p className="mt-2 text-red-600 dark:text-red-400">Failed to load prospects</p>
            </div>
          ) : !prospectsData?.data.length ? (
            <div className="p-8 text-center">
              <Users className="h-8 w-8 text-muted mx-auto" />
              <p className="mt-2 text-neutral-500 dark:text-neutral-400">No prospects found</p>
            </div>
          ) : (
            <>
              <table className="min-w-full divide-y divide-neutral-200 dark:divide-neutral-700">
                <thead className="bg-neutral-50 dark:bg-neutral-700">
                  <tr>
                    <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                      Name / Email
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                      Status
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                      Time to Tool
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                      NPS
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                      Events
                    </th>
                    <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                      Last Activity
                    </th>
                  </tr>
                </thead>
                <tbody className="bg-white dark:bg-neutral-800 divide-y divide-neutral-200 dark:divide-neutral-700">
                  {prospectsData.data.map((prospect) => (
                    <ProspectRow
                      key={prospect.id}
                      prospect={prospect}
                      onClick={() => setSelectedProspectId(prospect.id)}
                    />
                  ))}
                </tbody>
              </table>

              {/* Pagination */}
              {totalPages > 1 && (
                <div className="bg-neutral-50 dark:bg-neutral-700 px-6 py-3 flex items-center justify-between border-t dark:border-neutral-600">
                  <span className="text-sm text-neutral-500 dark:text-neutral-400">
                    Page {page} of {totalPages}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={() => setPage((p) => Math.max(1, p - 1))}
                      disabled={page === 1}
                      className="p-2 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-600 disabled:opacity-50 disabled:cursor-not-allowed dark:text-neutral-300"
                    >
                      <ChevronLeft className="h-5 w-5" />
                    </button>
                    <button
                      onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                      disabled={page === totalPages}
                      className="p-2 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-600 disabled:opacity-50 disabled:cursor-not-allowed dark:text-neutral-300"
                    >
                      <ChevronRight className="h-5 w-5" />
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </div>

        {/* Detail Modal */}
        {selectedProspectId && (
          <ProspectDetailModal
            prospect={selectedProspect}
            isLoading={detailLoading}
            onClose={() => setSelectedProspectId(null)}
          />
        )}
      </div>
    </div>
  );
}

// =============================================================================
// Sub-components
// =============================================================================

function MetricsHeader({
  metrics,
  isLoading,
}: {
  metrics: ProspectsMetricsResponse | undefined;
  isLoading: boolean;
}) {
  if (isLoading) {
    return (
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        {[...Array(4)].map((_, i) => (
          <div
            key={i}
            className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-neutral-200 dark:border-neutral-700 p-6 animate-pulse"
          >
            <div className="h-4 bg-neutral-200 rounded w-20 mb-2" />
            <div className="h-8 bg-neutral-200 rounded w-16" />
          </div>
        ))}
      </div>
    );
  }

  const nps = metrics?.nps;
  const npsScore =
    nps && nps.promoters + nps.passives + nps.detractors > 0 ? nps.nps_score.toFixed(1) : '—';

  return (
    <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
      <MetricCard
        title="Invites"
        value={metrics?.total_invited ?? '—'}
        subtitle={metrics ? `${metrics.total_active} active` : 'Unavailable'}
        icon={Users}
        color="bg-blue-500"
      />
      <MetricCard
        title="Active"
        value={metrics?.total_active ?? '—'}
        subtitle={metrics ? `${metrics.by_status?.converted ?? 0} converted` : 'Unavailable'}
        icon={TrendingUp}
        color="bg-green-500"
      />
      <MetricCard
        title="Avg Time to Tool"
        value={formatDuration(metrics?.avg_time_to_tool)}
        subtitle={metrics ? 'from first visit' : 'Unavailable'}
        icon={Clock}
        color="bg-purple-500"
      />
      <MetricCard
        title="NPS Score"
        value={npsScore}
        subtitle={nps ? `${nps.promoters} promoters` : 'Unavailable'}
        icon={Star}
        color="bg-amber-500"
      />
    </div>
  );
}

function MetricCard({
  title,
  value,
  subtitle,
  icon: Icon,
  color,
}: {
  title: string;
  value: string | number;
  subtitle: string;
  icon: typeof Users;
  color: string;
}) {
  return (
    <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-sm border border-neutral-200 dark:border-neutral-700 p-6">
      <div className="flex items-center gap-4">
        <div className={`rounded-lg p-3 ${color}`}>
          <Icon className="h-6 w-6 text-white" />
        </div>
        <div>
          <p className="text-sm font-medium text-neutral-500 dark:text-neutral-400">{title}</p>
          <p className="text-2xl font-bold text-neutral-900 dark:text-white">{value}</p>
          <p className="text-xs text-muted">{subtitle}</p>
        </div>
      </div>
    </div>
  );
}

function ProspectRow({ prospect, onClick }: { prospect: ProspectSummary; onClick: () => void }) {
  const statusStyle = statusColors[prospect.status];

  return (
    <tr
      onClick={onClick}
      className="hover:bg-neutral-50 dark:hover:bg-neutral-700 cursor-pointer transition-colors"
    >
      <td className="px-6 py-4">
        <div className="font-medium text-neutral-900 dark:text-white">
          <RowAction onActivate={onClick}>
            {prospect.first_name || prospect.last_name
              ? `${prospect.first_name ?? ''} ${prospect.last_name ?? ''}`.trim()
              : prospect.company || prospect.email}
          </RowAction>
        </div>
        <div className="text-sm text-neutral-500 dark:text-neutral-400">
          {prospect.email}
          {prospect.source && <span className="ml-2">{prospect.source}</span>}
          {prospect.role && (
            <span className="ml-2 text-xs bg-neutral-100 dark:bg-neutral-700 px-1.5 py-0.5 rounded">
              {prospect.role}
            </span>
          )}
        </div>
      </td>
      <td className="px-6 py-4">
        <span
          className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs font-medium ${statusStyle.bg} ${statusStyle.text}`}
        >
          <span className={`w-1.5 h-1.5 rounded-full ${statusStyle.dot}`} />
          {prospect.status}
        </span>
      </td>
      <td className="px-6 py-4 text-sm text-neutral-900 dark:text-white">
        {formatDuration(prospect.time_to_first_tool_seconds)}
      </td>
      <td className="px-6 py-4">
        {prospect.nps_score ? (
          <span
            className={`px-2 py-1 rounded-full text-xs font-medium ${npsColors[prospect.nps_category!]}`}
          >
            {prospect.nps_score}/10
          </span>
        ) : (
          <span className="text-muted">—</span>
        )}
      </td>
      <td className="px-6 py-4 text-sm text-neutral-900 dark:text-white">
        {prospect.total_events}
      </td>
      <td className="px-6 py-4 text-sm text-neutral-500 dark:text-neutral-400">
        {formatDate(prospect.last_activity_at)}
      </td>
    </tr>
  );
}

export function ProspectDetailModal({
  prospect,
  isLoading,
  onClose,
}: {
  prospect: ProspectDetail | undefined;
  isLoading: boolean;
  onClose: () => void;
}) {
  return (
    <Modal
      onClose={onClose}
      className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
      onClick={(e) => e.target === e.currentTarget && onClose()}
    >
      <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl w-full max-w-2xl max-h-[90vh] overflow-hidden flex flex-col">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b dark:border-neutral-700">
          <div>
            <ModalTitle as="h2" className="text-lg font-semibold text-neutral-900 dark:text-white">
              {isLoading || !prospect
                ? 'Prospect'
                : prospect.first_name || prospect.last_name
                  ? `${prospect.first_name ?? ''} ${prospect.last_name ?? ''}`.trim()
                  : prospect.company || prospect.email}
            </ModalTitle>
            {isLoading ? (
              <div className="mt-2 h-4 bg-neutral-200 dark:bg-neutral-700 rounded w-40 animate-pulse" />
            ) : (
              prospect && (
                <p className="text-sm text-neutral-500 dark:text-neutral-400">
                  {prospect.email}
                  {prospect.company && ` · ${prospect.company}`}
                </p>
              )
            )}
          </div>
          <button
            aria-label="Close dialog"
            type="button"
            onClick={onClose}
            className="p-2 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
          >
            <X className="h-5 w-5 text-neutral-500 dark:text-neutral-400" />
          </button>
        </div>

        {/* Body */}
        <div className="flex-1 overflow-y-auto p-6 space-y-6">
          {isLoading ? (
            <div className="animate-pulse space-y-4">
              <div className="h-4 bg-neutral-200 dark:bg-neutral-700 rounded w-3/4" />
              <div className="h-4 bg-neutral-200 dark:bg-neutral-700 rounded w-1/2" />
              <div className="h-32 bg-neutral-200 dark:bg-neutral-700 rounded" />
            </div>
          ) : prospect ? (
            <>
              {/* Info Grid */}
              <div className="grid grid-cols-2 gap-4">
                <InfoItem label="Status" value={prospect.status} />
                <InfoItem label="Role" value={prospect.role || '—'} />
                <InfoItem label="Company" value={prospect.company || '—'} />
                <InfoItem label="Source" value={prospect.source || '—'} />
                <InfoItem
                  label={prospect.expires_at ? 'Invited' : 'Created'}
                  value={formatDate(prospect.created_at)}
                />
                <InfoItem label="First Visit" value={formatDate(prospect.opened_at)} />
                <InfoItem
                  label="Time to Tool"
                  value={formatDuration(prospect.metrics.time_to_first_tool_seconds)}
                />
                <InfoItem
                  label="NPS"
                  value={prospect.nps_score ? `${prospect.nps_score}/10` : '—'}
                />
              </div>

              {/* NPS Feedback */}
              {prospect.nps_comment && (
                <div className="bg-blue-50 dark:bg-blue-900/20 rounded-lg p-4">
                  <p className="text-sm font-medium text-blue-800 dark:text-blue-400 mb-1">
                    Feedback
                  </p>
                  <p className="text-blue-700 dark:text-blue-300">
                    &ldquo;{prospect.nps_comment}&rdquo;
                  </p>
                </div>
              )}

              {/* Metrics */}
              <div className="grid grid-cols-3 gap-4">
                <StatBox
                  icon={MousePointerClick}
                  label="Tools Called"
                  value={prospect.metrics.tools_called_count}
                />
                <StatBox
                  icon={Eye}
                  label="Pages Viewed"
                  value={prospect.metrics.pages_viewed_count}
                />
                <StatBox
                  icon={AlertTriangle}
                  label="Errors"
                  value={prospect.metrics.errors_count}
                  highlight={prospect.metrics.errors_count > 0}
                />
              </div>

              {/* Timeline */}
              <div>
                <h3 className="text-sm font-medium text-neutral-900 dark:text-white mb-3">
                  Timeline ({prospect.timeline.length} events)
                </h3>
                <div className="space-y-2 max-h-64 overflow-y-auto">
                  {prospect.timeline.map((event) => (
                    <TimelineEvent key={event.id} event={event} />
                  ))}
                </div>
              </div>

              {/* Errors */}
              {prospect.errors.length > 0 && (
                <div>
                  <h3 className="text-sm font-medium text-red-700 dark:text-red-400 mb-3">
                    Errors ({prospect.errors.length})
                  </h3>
                  <div className="space-y-2">
                    {prospect.errors.map((event) => (
                      <div
                        key={event.id}
                        className="bg-red-50 dark:bg-red-900/20 rounded-lg p-3 text-sm text-red-700 dark:text-red-400"
                      >
                        <span className="text-xs text-red-500 dark:text-red-500">
                          {formatDate(event.timestamp)}
                        </span>
                        <span className="mx-2">—</span>
                        {(event.metadata as { error?: string }).error || 'Unknown error'}
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          ) : (
            <p className="text-neutral-500 dark:text-neutral-400">Prospect not found</p>
          )}
        </div>
      </div>
    </Modal>
  );
}

function InfoItem({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <p className="text-xs text-neutral-500 dark:text-neutral-400">{label}</p>
      <p className="text-sm font-medium text-neutral-900 dark:text-white capitalize">{value}</p>
    </div>
  );
}

function StatBox({
  icon: Icon,
  label,
  value,
  highlight,
}: {
  icon: typeof Activity;
  label: string;
  value: number;
  highlight?: boolean;
}) {
  return (
    <div
      className={`rounded-lg p-3 text-center ${highlight ? 'bg-red-50 dark:bg-red-900/20' : 'bg-neutral-50 dark:bg-neutral-700'}`}
    >
      <Icon
        className={`h-5 w-5 mx-auto ${highlight ? 'text-red-500' : 'text-muted dark:text-neutral-400'}`}
      />
      <p className="text-lg font-semibold text-neutral-900 dark:text-white mt-1">{value}</p>
      <p className="text-xs text-neutral-500 dark:text-neutral-400">{label}</p>
    </div>
  );
}

function TimelineEvent({ event }: { event: ProspectDetail['timeline'][0] }) {
  const eventIcons: Record<string, typeof Activity> = {
    invite_opened: Eye,
    tool_called: MousePointerClick,
    page_viewed: Eye,
    error_encountered: AlertTriangle,
  };

  const Icon = eventIcons[event.event_type] || Activity;

  return (
    <div className="flex items-start gap-3 text-sm">
      <span className="text-xs text-muted w-20 flex-shrink-0">
        {new Date(event.timestamp).toLocaleTimeString('fr-FR', {
          hour: '2-digit',
          minute: '2-digit',
        })}
      </span>
      <Icon className="h-4 w-4 text-muted mt-0.5 flex-shrink-0" />
      <div className="flex-1">
        <span className="font-medium text-neutral-700 dark:text-neutral-300">
          {event.event_type}
          {['provisioning_started', 'self_service_created'].includes(event.event_type) &&
            typeof event.metadata.status === 'string' &&
            ` · ${event.metadata.status}`}
        </span>
        {event.is_first_tool_call && (
          <span className="ml-2 text-xs bg-green-100 text-green-700 dark:bg-green-900/30 dark:text-green-400 px-1.5 py-0.5 rounded">
            First!
          </span>
        )}
        {(event.metadata as { tool?: string; page?: string }).tool && (
          <span className="ml-2 text-neutral-500 dark:text-neutral-400">
            {(event.metadata as { tool: string }).tool}
          </span>
        )}
        {(event.metadata as { page?: string }).page && (
          <span className="ml-2 text-neutral-500 dark:text-neutral-400">
            {(event.metadata as { page: string }).page}
          </span>
        )}
      </div>
    </div>
  );
}
