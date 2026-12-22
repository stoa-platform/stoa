import { RowAction } from '@stoa/shared/components/RowAction';
import { useState } from 'react';
import { AlertTriangle, ChevronLeft, ChevronRight, Inbox } from 'lucide-react';

export interface TraceSpan {
  name: string;
  service: string;
  startOffsetMs: number;
  durationMs: number;
  status: 'success' | 'error' | 'timeout';
}

export interface TraceEntry {
  id: string;
  route: string;
  method: string;
  mode: string;
  statusCode: number;
  durationMs: number;
  timestamp: string;
  spans: TraceSpan[];
}

interface LiveTracesProps {
  traces: TraceEntry[];
  onSelectTrace?: (traceId: string) => void;
  pageSize?: number;
  emptyMessage?: string;
}

const ENVOY_MODE = 'envoy';

const COLS = ['id', 'timestamp', 'method', 'route', 'mode', 'statusCode', 'durationMs'] as const;

function csvCell(value: string | number): string {
  let text = String(value);
  // Neutralize spreadsheet formulas even after whitespace or control characters.
  if (/^[\s\p{Cc}]*[=+@\t\r-]/u.test(text)) text = "'" + text;
  return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
}

function exportCsv(traces: TraceEntry[]) {
  if (!traces.length) return;
  const rows = traces.map((trace) => COLS.map((key) => csvCell(trace[key])).join(','));
  const csv = [COLS.join(','), ...rows].join('\r\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8' });
  const link = document.createElement('a');
  const url = URL.createObjectURL(blob);
  try {
    link.href = url;
    link.download = 'live-traces.csv';
    document.body.appendChild(link);
    link.click();
  } finally {
    link.remove();
    URL.revokeObjectURL(url);
  }
}

const MODE_LABELS: Record<string, string> = {
  'edge-mcp': 'Gateway',
  sidecar: 'Link',
  connect: 'Connect',
  [ENVOY_MODE]: 'Envoy',
};

function isEnvoyTrace(trace: TraceEntry): boolean {
  return trace.mode === ENVOY_MODE;
}

const SPAN_COLORS: Record<string, string> = {
  gateway_ingress: '#3B82F6',
  auth_validation: '#8B5CF6',
  rate_limiting: '#F59E0B',
  policy_eval: '#6366F1',
  routing: '#6B7280',
  backend_call: '#10B981',
  database_query: '#06B6D4',
  response_transform: '#6366F1',
  error: '#EF4444',
};

function spanColor(name: string, status: string): string {
  if (status === 'error') return SPAN_COLORS.error;
  return SPAN_COLORS[name] || '#6B7280';
}

function statusBadge(code: number): { bg: string; text: string } {
  if (code >= 500)
    return { bg: 'bg-red-100 dark:bg-red-900/30', text: 'text-red-700 dark:text-red-400' };
  if (code >= 400)
    return {
      bg: 'bg-yellow-100 dark:bg-yellow-900/30',
      text: 'text-yellow-700 dark:text-yellow-400',
    };
  return { bg: 'bg-green-100 dark:bg-green-900/30', text: 'text-green-700 dark:text-green-400' };
}

function modeBadge(mode: string): { bg: string; text: string } {
  const map: Record<string, { bg: string; text: string }> = {
    'edge-mcp': { bg: 'bg-blue-100 dark:bg-blue-900/30', text: 'text-blue-700 dark:text-blue-300' },
    sidecar: {
      bg: 'bg-green-100 dark:bg-green-900/30',
      text: 'text-green-700 dark:text-green-300',
    },
    connect: {
      bg: 'bg-orange-100 dark:bg-orange-900/30',
      text: 'text-orange-700 dark:text-orange-300',
    },
  };
  return (
    map[mode] || {
      bg: 'bg-neutral-100 dark:bg-neutral-800',
      text: 'text-neutral-600 dark:text-neutral-400',
    }
  );
}

function formatTimestamp(ts: string): string {
  const d = new Date(ts);
  return `${d.getHours().toString().padStart(2, '0')}:${d.getMinutes().toString().padStart(2, '0')}:${d.getSeconds().toString().padStart(2, '0')}`;
}

function WaterfallBar({ spans, totalMs }: { spans: TraceSpan[]; totalMs: number }) {
  if (totalMs <= 0 || spans.length === 0) return <div className="h-4" />;

  return (
    <div className="relative h-4 w-full bg-neutral-100 dark:bg-neutral-700 rounded overflow-hidden">
      {spans.map((span, i) => {
        const left = (span.startOffsetMs / totalMs) * 100;
        const width = Math.max((span.durationMs / totalMs) * 100, 1);
        return (
          <div
            key={i}
            className="absolute top-0 h-full rounded-sm"
            style={{
              left: `${left}%`,
              width: `${width}%`,
              backgroundColor: spanColor(span.name, span.status),
            }}
            title={`${span.name} (${span.service}) — ${span.durationMs}ms`}
          />
        );
      })}
    </div>
  );
}

export function LiveTraces({
  traces,
  onSelectTrace,
  pageSize: requestedPageSize = 10,
  emptyMessage,
}: LiveTracesProps) {
  const [page, setPage] = useState(0);
  const [search, setSearch] = useState('');
  const [mode, setMode] = useState('');
  const [envoyOnly, setEnvoyOnly] = useState(false);
  const query = search.trim().toLowerCase();
  const filteredTraces = traces.filter(
    (trace) =>
      (envoyOnly ? isEnvoyTrace(trace) : !mode || trace.mode === mode) &&
      (!query ||
        trace.id.toLowerCase().includes(query) ||
        trace.route.toLowerCase().includes(query))
  );
  const pageSize =
    Number.isInteger(requestedPageSize) && requestedPageSize > 0 ? requestedPageSize : 10;
  const totalPages = Math.ceil(filteredTraces.length / pageSize);
  const lastPage = Math.max(0, totalPages - 1);
  const effectivePage = Math.min(page, lastPage);

  if (page > lastPage) {
    setPage(effectivePage);
  }

  const exportButton = (
    <button
      type="button"
      data-testid="live-traces-export-csv"
      disabled={!filteredTraces.length}
      onClick={() => exportCsv(filteredTraces)}
      className="rounded border px-3 py-2 text-sm font-medium hover:bg-neutral-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-neutral-700 dark:hover:bg-neutral-700"
    >
      Exporter CSV
    </button>
  );

  if (traces.length === 0) {
    return (
      <div className="h-[200px] flex flex-col items-center justify-center gap-3 text-center">
        <Inbox className="h-8 w-8 text-neutral-300 dark:text-neutral-600" />
        <p className="text-sm text-neutral-500 dark:text-neutral-400 max-w-md">
          {emptyMessage || 'No recent traces'}
        </p>
        {exportButton}
      </div>
    );
  }

  const start = effectivePage * pageSize;
  const end = Math.min(start + pageSize, filteredTraces.length);
  const pagedTraces = filteredTraces.slice(start, end);

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <input
          type="search"
          aria-label="Search by trace ID or route"
          placeholder="Search by trace ID or route"
          value={search}
          onChange={(event) => {
            setSearch(event.target.value);
            setPage(0);
          }}
          className="min-w-0 flex-1 rounded border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-700 dark:bg-neutral-800"
        />
        <label className="flex items-center gap-2 text-sm">
          Mode
          <select
            value={mode}
            onChange={(event) => {
              const nextMode = event.target.value;
              setMode(nextMode);
              if (envoyOnly && nextMode !== ENVOY_MODE) {
                setEnvoyOnly(false);
              }
              setPage(0);
            }}
            className="rounded border border-neutral-300 bg-white px-3 py-2 dark:border-neutral-700 dark:bg-neutral-800"
          >
            <option value="">Tous</option>
            {Object.entries(MODE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <button
          type="button"
          aria-pressed={envoyOnly}
          data-testid="live-traces-envoy-only-toggle"
          onClick={() => {
            setEnvoyOnly((prev) => !prev);
            setPage(0);
          }}
          className={`rounded border px-3 py-2 text-sm font-medium transition-colors ${
            envoyOnly
              ? 'border-blue-600 bg-blue-600 text-white'
              : 'border-neutral-300 bg-white text-neutral-700 hover:bg-neutral-50 dark:border-neutral-700 dark:bg-neutral-800 dark:text-neutral-300 dark:hover:bg-neutral-700'
          }`}
        >
          Envoy uniquement
        </button>
        {exportButton}
      </div>

      {/* Span legend */}
      <div className="flex flex-wrap gap-3 mb-3">
        {Object.entries(SPAN_COLORS).map(([name, color]) => (
          <div key={name} className="flex items-center gap-1.5">
            <div className="w-2.5 h-2.5 rounded-sm" style={{ backgroundColor: color }} />
            <span className="text-[10px] text-neutral-500 dark:text-neutral-400 capitalize">
              {name.replace(/_/g, ' ')}
            </span>
          </div>
        ))}
      </div>

      {/* Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <thead>
            <tr className="text-left text-xs text-neutral-500 dark:text-neutral-400 border-b border-neutral-200 dark:border-neutral-700">
              <th className="pb-2 pr-2 font-medium">Time</th>
              <th className="pb-2 pr-2 font-medium">Route</th>
              <th className="pb-2 pr-2 font-medium">Mode</th>
              <th className="pb-2 pr-2 font-medium w-[30%]">Trace Waterfall</th>
              <th className="pb-2 pr-2 font-medium text-right">Duration</th>
              <th className="pb-2 font-medium text-right">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-neutral-100 dark:divide-neutral-800">
            {filteredTraces.length === 0 && (
              <tr>
                <td colSpan={6} className="py-4 text-center text-neutral-500 dark:text-neutral-400">
                  <span role="status">No matching traces</span>
                </td>
              </tr>
            )}
            {pagedTraces.map((t) => {
              const isServerError = t.statusCode >= 500;
              const isClientError = t.statusCode >= 400 && t.statusCode < 500;
              const sb = statusBadge(t.statusCode);
              const mb = modeBadge(t.mode);

              return (
                <tr
                  key={t.id}
                  className={`${
                    isServerError
                      ? 'bg-red-50/50 dark:bg-red-900/10'
                      : isClientError
                        ? 'bg-yellow-50/40 dark:bg-yellow-900/10'
                        : 'hover:bg-neutral-50 dark:hover:bg-neutral-800/50'
                  } cursor-pointer transition-colors`}
                  onClick={() => onSelectTrace?.(t.id)}
                >
                  <td className="py-2 pr-2 text-xs text-neutral-500 dark:text-neutral-400 tabular-nums">
                    {formatTimestamp(t.timestamp)}
                  </td>
                  <td className="py-2 pr-2">
                    <div className="flex items-center gap-1.5">
                      {isServerError && (
                        <AlertTriangle className="h-3 w-3 text-red-500 flex-shrink-0" />
                      )}
                      <span className="font-mono text-xs text-neutral-700 dark:text-neutral-300 truncate max-w-[180px]">
                        <RowAction
                          aria-label={`View trace ${t.method} ${t.route}`}
                          onActivate={() => onSelectTrace?.(t.id)}
                        >
                          {t.method} {t.route}
                        </RowAction>
                      </span>
                    </div>
                  </td>
                  <td className="py-2 pr-2">
                    <span
                      className={`inline-flex px-1.5 py-0.5 text-[10px] font-medium rounded ${mb.bg} ${mb.text}`}
                    >
                      {MODE_LABELS[t.mode] || t.mode}
                    </span>
                  </td>
                  <td className="py-2 pr-2">
                    <WaterfallBar spans={t.spans} totalMs={t.durationMs} />
                  </td>
                  <td className="py-2 pr-2 text-right text-xs tabular-nums text-neutral-700 dark:text-neutral-300">
                    {t.durationMs}ms
                  </td>
                  <td className="py-2 text-right">
                    <span
                      className={`inline-flex px-1.5 py-0.5 text-[10px] font-medium rounded ${sb.bg} ${sb.text}`}
                    >
                      {t.statusCode}
                    </span>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Pagination */}
      {totalPages > 1 && (
        <div className="flex items-center justify-between mt-3 pt-3 border-t border-neutral-200 dark:border-neutral-700">
          <span className="text-xs text-neutral-500 dark:text-neutral-400">
            {start + 1}–{end} of {filteredTraces.length}
          </span>
          <div className="flex items-center gap-1">
            <button
              aria-label="Previous page"
              onClick={() => setPage(Math.max(0, effectivePage - 1))}
              disabled={effectivePage === 0}
              className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-700 disabled:opacity-30"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            {Array.from({ length: totalPages }, (_, i) => (
              <button
                key={i}
                onClick={() => setPage(i)}
                className={`px-2 py-0.5 text-xs rounded ${
                  i === effectivePage
                    ? 'bg-blue-600 text-white'
                    : 'text-neutral-600 dark:text-neutral-400 hover:bg-neutral-100 dark:hover:bg-neutral-700'
                }`}
              >
                {i + 1}
              </button>
            ))}
            <button
              aria-label="Next page"
              onClick={() => setPage(Math.min(lastPage, effectivePage + 1))}
              disabled={effectivePage === lastPage}
              className="p-1 rounded hover:bg-neutral-100 dark:hover:bg-neutral-700 disabled:opacity-30"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
