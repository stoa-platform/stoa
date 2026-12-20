/**
 * CallsTable Component - CAB-280
 * Table des derniers appels MCP avec filtres
 */

import { useState, useMemo, useEffect, memo } from 'react';
import { Check, X, Clock } from 'lucide-react';
import type { UsageCall, UsageCallStatus } from '../../types';
import { formatLatency } from '../../services/usage';

interface CallsTableProps {
  calls: UsageCall[];
  isLoading?: boolean;
  onFilterChange?: (status: UsageCallStatus | null, toolId: string | null) => void;
}

function StatusBadge({ status }: { status: UsageCallStatus }) {
  const configs = {
    success: {
      icon: <Check className="w-3 h-3" />,
      bg: 'bg-emerald-100 dark:bg-emerald-900/30',
      text: 'text-emerald-700 dark:text-emerald-400',
      label: 'Success',
    },
    error: {
      icon: <X className="w-3 h-3" />,
      bg: 'bg-red-100 dark:bg-red-900/30',
      text: 'text-red-700 dark:text-red-400',
      label: 'Error',
    },
    timeout: {
      icon: <Clock className="w-3 h-3" />,
      bg: 'bg-amber-100 dark:bg-amber-900/30',
      text: 'text-amber-700 dark:text-amber-400',
      label: 'Timeout',
    },
  };

  const config = configs[status];

  return (
    <span
      className={`
      inline-flex items-center gap-1 px-2 py-1 rounded-full text-xs font-medium
      ${config.bg} ${config.text}
    `}
    >
      {config.icon}
      {config.label}
    </span>
  );
}

function formatTimestamp(timestamp: string): string {
  const date = new Date(timestamp);
  if (!Number.isFinite(date.getTime())) return '—';
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);

  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m ago`;

  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;

  return date.toLocaleDateString('en-US', {
    day: '2-digit',
    month: 'short',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function TableSkeleton() {
  return (
    <div className="animate-pulse">
      {[...Array(5)].map((_, i) => (
        <div
          key={i}
          className="flex items-center gap-4 p-4 border-b border-neutral-100 dark:border-neutral-700"
        >
          <div className="h-4 w-20 bg-neutral-200 dark:bg-neutral-700 rounded" />
          <div className="h-4 w-32 bg-neutral-200 dark:bg-neutral-700 rounded flex-1" />
          <div className="h-6 w-16 bg-neutral-200 dark:bg-neutral-700 rounded-full" />
          <div className="h-4 w-16 bg-neutral-200 dark:bg-neutral-700 rounded" />
        </div>
      ))}
    </div>
  );
}

const PAGE_SIZE = 25;

export const CallsTable = memo(function CallsTable({
  calls,
  isLoading = false,
  onFilterChange,
}: CallsTableProps) {
  const [selectedStatus, setSelectedStatus] = useState<UsageCallStatus | null>(null);
  const [currentPage, setCurrentPage] = useState(1);

  const handleStatusFilter = (status: UsageCallStatus | null) => {
    setSelectedStatus(status);
    onFilterChange?.(status, null);
  };

  // Reset to page 1 when filter changes
  useEffect(() => {
    setCurrentPage(1);
  }, [selectedStatus]);

  // Memoize filtered calls for performance
  const filteredCalls = useMemo(
    () => (selectedStatus ? calls.filter((c) => c.status === selectedStatus) : calls),
    [calls, selectedStatus]
  );

  // Calculate pagination
  const totalPages = Math.max(1, Math.ceil(filteredCalls.length / PAGE_SIZE));

  useEffect(() => {
    setCurrentPage((page) => Math.min(page, totalPages));
  }, [totalPages]);

  // Memoize paginated calls
  const paginatedCalls = useMemo(
    () => filteredCalls.slice((currentPage - 1) * PAGE_SIZE, currentPage * PAGE_SIZE),
    [filteredCalls, currentPage]
  );

  return (
    <div className="rounded-xl border border-neutral-200 dark:border-neutral-700 bg-white dark:bg-neutral-800 overflow-hidden">
      {/* Header avec filtres */}
      <div className="flex items-center justify-between p-4 border-b border-neutral-100 dark:border-neutral-700">
        <h3 className="text-lg font-semibold text-neutral-900 dark:text-white">Recent Calls</h3>

        <div className="flex items-center gap-2">
          <span className="text-sm text-neutral-500 dark:text-neutral-400 mr-2">Filter:</span>

          {(['all', 'success', 'error', 'timeout'] as const).map((status) => (
            <button
              key={status}
              onClick={() =>
                handleStatusFilter(status === 'all' ? null : (status as UsageCallStatus))
              }
              className={`
                px-3 py-1.5 rounded-lg text-xs font-medium transition-colors
                ${
                  (status === 'all' && !selectedStatus) || selectedStatus === status
                    ? 'bg-primary-100 dark:bg-primary-900/30 text-primary-700 dark:text-primary-300 border border-primary-200 dark:border-primary-700'
                    : 'bg-neutral-50 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300 border border-transparent hover:bg-neutral-100 dark:hover:bg-neutral-600'
                }
              `}
            >
              {status === 'all' ? 'All' : status.charAt(0).toUpperCase() + status.slice(1)}
            </button>
          ))}
        </div>
      </div>

      {/* Table */}
      {isLoading ? (
        <TableSkeleton />
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead>
              <tr className="text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider border-b border-neutral-100 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900">
                <th className="px-4 py-3">Time</th>
                <th className="px-4 py-3">Tool</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3 text-right">Latency</th>
              </tr>
            </thead>
            <tbody>
              {paginatedCalls.map((call) => (
                <tr
                  key={call.id}
                  className="border-b border-neutral-50 dark:border-neutral-700/50 hover:bg-neutral-50 dark:hover:bg-neutral-700 transition-colors"
                >
                  <td className="px-4 py-3">
                    <span className="text-sm text-neutral-500 dark:text-neutral-400">
                      {formatTimestamp(call.timestamp)}
                    </span>
                  </td>
                  <td className="px-4 py-3">
                    <div>
                      <div className="text-sm font-medium text-neutral-900 dark:text-white">
                        {call.tool_name}
                      </div>
                      <div className="text-xs text-muted">{call.tool_id}</div>
                    </div>
                  </td>
                  <td className="px-4 py-3">
                    <StatusBadge status={call.status} />
                  </td>
                  <td className="px-4 py-3 text-right">
                    <span
                      className={`
                      text-sm font-mono
                      ${call.latency_ms > 500 ? 'text-amber-600 dark:text-amber-400' : 'text-neutral-600 dark:text-neutral-300'}
                    `}
                    >
                      {formatLatency(call.latency_ms)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {/* Empty state */}
          {paginatedCalls.length === 0 && (
            <div className="p-8 text-center">
              <p className="text-neutral-500 dark:text-neutral-400">No calls found</p>
            </div>
          )}
        </div>
      )}

      {/* Footer with pagination */}
      <div className="flex items-center justify-between px-4 py-3 border-t border-neutral-100 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900">
        <span className="text-sm text-neutral-500 dark:text-neutral-400">
          {filteredCalls.length} results — Page {currentPage}/{totalPages}
        </span>
        <div className="flex gap-2">
          <button
            onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
            disabled={currentPage === 1}
            className="px-3 py-1 text-sm rounded border border-neutral-300 dark:border-neutral-600 disabled:opacity-50 hover:bg-neutral-100 dark:hover:bg-neutral-800 transition-colors"
          >
            Previous
          </button>
          <button
            onClick={() => setCurrentPage((p) => Math.min(totalPages, p + 1))}
            disabled={currentPage === totalPages}
            className="px-3 py-1 text-sm rounded border border-neutral-300 dark:border-neutral-600 disabled:opacity-50 hover:bg-neutral-100 dark:hover:bg-neutral-800 transition-colors"
          >
            Next
          </button>
        </div>
      </div>
    </div>
  );
});
