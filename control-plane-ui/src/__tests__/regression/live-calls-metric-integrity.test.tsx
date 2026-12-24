/**
 * Regression: Live Calls must use current Prometheus route labels.
 *
 * PR-2 evidence showed current stoa_http_* series expose http_route, not path.
 * The dashboard must not collapse route panels into fabricated "unknown" rows.
 */
import { Profiler } from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { act, fireEvent, screen } from '@testing-library/react';
import { renderWithProviders } from '../../test/helpers';
import { usePrometheusQuery, usePrometheusRange } from '../../hooks/usePrometheus';
import { apiService } from '../../services/api';
import { httpClient } from '../../services/http';
import { CallFlowDashboard } from '../../pages/CallFlow/CallFlowDashboard';
import { LiveTraces, type TraceEntry } from '../../pages/CallFlow/components/LiveTraces';
import {
  buildLiveCallsQueries,
  HEATMAP_EMPTY_MESSAGE,
  METRICS_TRACES_SPLIT_MESSAGE,
  MODE_FILTER,
  ROUTE_LABEL,
} from '../../pages/CallFlow/metrics';

const mocks = vi.hoisted(() => ({
  getTransactions: vi.fn(),
  refetch: vi.fn(),
}));

vi.mock('../../hooks/usePrometheus', async () => {
  const actual = await vi.importActual<typeof import('../../hooks/usePrometheus')>(
    '../../hooks/usePrometheus'
  );
  return {
    ...actual,
    usePrometheusQuery: vi.fn(),
    usePrometheusRange: vi.fn(),
  };
});

vi.mock('../../services/api', () => ({
  apiService: {
    getTransactions: mocks.getTransactions,
  },
}));

function vector(value: number, metric: Record<string, string> = {}) {
  return [{ metric, value: [123, String(value)] as [number, string] }];
}

function statusVectors(values: Record<string, number>) {
  return Object.entries(values).map(([status, value]) => ({
    metric: { status },
    value: [123, String(value)] as [number, string],
  }));
}

function mockLiveCallsMetrics(totalRequests = 42, statusMix: Record<string, number> = {}) {
  vi.mocked(usePrometheusQuery).mockImplementation((query: string) => {
    if (query.startsWith('sum(increase(stoa_http_requests_total') && !query.includes('status=')) {
      return { data: vector(totalRequests), loading: false, error: null, refetch: mocks.refetch };
    }
    if (query.includes('status=~"2..|3..|4..|5.."')) {
      return {
        data: statusVectors(statusMix),
        loading: false,
        error: null,
        refetch: mocks.refetch,
      };
    }
    if (query.includes('sum by (status)') && query.includes('status=~"4.."')) {
      return {
        data: statusVectors(
          Object.fromEntries(Object.entries(statusMix).filter(([s]) => s[0] === '4'))
        ),
        loading: false,
        error: null,
        refetch: mocks.refetch,
      };
    }
    if (query.includes('sum by (status)') && query.includes('status=~"5.."')) {
      return {
        data: statusVectors(
          Object.fromEntries(Object.entries(statusMix).filter(([s]) => s[0] === '5'))
        ),
        loading: false,
        error: null,
        refetch: mocks.refetch,
      };
    }
    if (query.includes('status=~"5.."')) {
      const serverFailures = Object.entries(statusMix)
        .filter(([status]) => status[0] === '5')
        .reduce((sum, [, value]) => sum + value, 0);
      return {
        data: vector(serverFailures),
        loading: false,
        error: null,
        refetch: mocks.refetch,
      };
    }
    if (query.includes('status=~')) {
      return { data: vector(0), loading: false, error: null, refetch: mocks.refetch };
    }
    if (query.startsWith('histogram_quantile')) {
      return { data: vector(0.05), loading: false, error: null, refetch: mocks.refetch };
    }
    if (query.startsWith('count(count by (job)')) {
      return { data: vector(1), loading: false, error: null, refetch: mocks.refetch };
    }
    return { data: [], loading: false, error: null, refetch: mocks.refetch };
  });

  vi.mocked(usePrometheusRange).mockReturnValue({
    data: [],
    loading: false,
    error: null,
    refetch: mocks.refetch,
  });
  vi.mocked(apiService.getTransactions).mockResolvedValue({ transactions: [] });
}

describe('regression/live-calls-metric-integrity', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockLiveCallsMetrics();
  });

  it('builds route-level PromQL with http_route and the shared mode scope', () => {
    const queries = buildLiveCallsQueries('1h');
    const queryText = Object.values(queries).join('\n');

    expect(queries.topRoutesP95).toContain(`sum by (le, ${ROUTE_LABEL})`);
    expect(queries.topRoutesCalls).toContain(`sum by (${ROUTE_LABEL})`);
    expect(queries.trafficHeatmap).toContain(`sum by (${ROUTE_LABEL})`);
    expect(queries.trafficHeatmap).toContain('[1h]');
    expect(queries.activeModes).toContain('count by (job)');
    expect(queries.activeModes).not.toContain('path');
    expect(queries.errorsByStatus).toContain('status=~"5.."');
    expect(queries.errorsByStatus).not.toContain('4..');
    expect(queries.clientErrorsByStatus).toContain('status=~"4.."');
    expect(queries.statusMix).toContain('status=~"2..|3..|4..|5.."');
    expect(queryText).toContain(MODE_FILTER);
    expect(queryText).not.toMatch(/sum by \(path\)|count by \(path\)|metric\.path/);
  });

  it('stops polling when Off, allows manual refresh, and resumes at each selected interval', async () => {
    const hooks = await vi.importActual<typeof import('../../hooks/usePrometheus')>(
      '../../hooks/usePrometheus'
    );
    vi.mocked(usePrometheusQuery).mockImplementation(hooks.usePrometheusQuery);
    vi.mocked(usePrometheusRange).mockImplementation(hooks.usePrometheusRange);
    const get = vi.spyOn(httpClient, 'get').mockResolvedValue({ data: { data: { result: [] } } });
    const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));
    const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

    vi.useFakeTimers();
    try {
      renderWithProviders(<CallFlowDashboard />, { route: '/observability/live-calls' });
      click('Off');
      get.mockClear();
      await advance(60_000);
      expect(get).not.toHaveBeenCalled();

      click('Refresh');
      expect(get).toHaveBeenCalledTimes(19);

      for (const seconds of [15, 30, 60]) {
        click(`${seconds}s`);
        // Changing the interval also triggers an immediate fetch.
        get.mockClear();
        await advance(seconds * 1000 - 1);
        expect(get).not.toHaveBeenCalled();
        await advance(1);
        expect(get).toHaveBeenCalledTimes(19);
      }
    } finally {
      vi.useRealTimers();
      get.mockRestore();
    }
  });

  it('separates status semantics into success mix, client errors, and 5xx failures', async () => {
    mockLiveCallsMetrics(100, { '200': 95, '302': 2, '404': 2, '500': 1 });

    renderWithProviders(<CallFlowDashboard />, { route: '/observability/live-calls' });

    expect(await screen.findByRole('heading', { name: 'Status Mix' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Failures (5xx only)' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Client errors (4xx)' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Error Breakdown' })).not.toBeInTheDocument();
    expect(screen.getByTestId('status-mix-share-2xx')).toHaveTextContent('95.0%');
  });

  it('shows a scope mismatch banner when total requests exist but mode breakdowns are empty', async () => {
    renderWithProviders(<CallFlowDashboard />, { route: '/observability/live-calls' });

    expect(
      await screen.findByText(
        /Total requests are available, but no Gateway\/Link\/Connect breakdown traffic was found/
      )
    ).toBeInTheDocument();
  });

  it('clarifies metrics and traces are separate pipelines when requests exist but traces are empty', async () => {
    renderWithProviders(<CallFlowDashboard />, { route: '/observability/live-calls' });

    expect(await screen.findByText(METRICS_TRACES_SPLIT_MESSAGE)).toBeInTheDocument();
  });

  it('renders a neutral heatmap empty state when route traffic is absent', async () => {
    renderWithProviders(<CallFlowDashboard />, { route: '/observability/live-calls' });

    expect(await screen.findByText(HEATMAP_EMPTY_MESSAGE)).toBeInTheDocument();
    expect(screen.queryByText(/traffic heatmap unavailable/i)).not.toBeInTheDocument();
  });
});

describe('regression/live-traces-pagination', () => {
  const traces: TraceEntry[] = Array.from({ length: 21 }, (_, i) => ({
    id: `trace-${i + 1}`,
    route: `/calls/${i + 1}`,
    method: 'GET',
    mode: 'edge-mcp',
    statusCode: 200,
    durationMs: 10,
    timestamp: '2026-03-17T12:00:00Z',
    spans: [],
  }));

  function selectPage(page: number) {
    fireEvent.click(screen.getByRole('button', { name: String(page) }));
  }

  it('shows all four remaining traces on the first commit after page three disappears', () => {
    // rerender flushes effects, so capture the rows before an effect can correct an empty table.
    const rowCounts: number[] = [];
    const recordRows = () => {
      rowCounts.push(screen.queryAllByRole('button', { name: /^View trace / }).length);
    };
    const table = (entries: TraceEntry[]) => (
      <Profiler id="traces" onRender={recordRows}>
        <LiveTraces traces={entries} />
      </Profiler>
    );
    const { rerender } = renderWithProviders(table(traces));
    selectPage(3);
    expect(screen.getByText('21–21 of 21')).toBeInTheDocument();

    rowCounts.length = 0;
    rerender(table(traces.slice(0, 4)));

    expect(rowCounts[0]).toBe(4);
    for (const trace of traces.slice(0, 4)) {
      expect(screen.getByText(`GET ${trace.route}`)).toBeInTheDocument();
    }
    expect(screen.queryByRole('button', { name: '1' })).not.toBeInTheDocument();
  });

  it('moves from page three to page two when only twelve traces remain', () => {
    const { rerender } = renderWithProviders(<LiveTraces traces={traces} />);
    selectPage(3);

    rerender(<LiveTraces traces={traces.slice(0, 12)} />);

    expect(screen.getByText('11–12 of 12')).toBeInTheDocument();
    expect(screen.getByText('GET /calls/11')).toBeInTheDocument();
    expect(screen.getByText('GET /calls/12')).toBeInTheDocument();

    rerender(<LiveTraces traces={traces} />);
    expect(screen.getByText('11–20 of 21')).toBeInTheDocument();
  });

  it('shows the empty state and starts on page one when traces return', () => {
    const { rerender } = renderWithProviders(<LiveTraces traces={traces} />);
    selectPage(3);

    rerender(<LiveTraces traces={[]} />);
    expect(screen.getByText('No recent traces')).toBeInTheDocument();
    expect(screen.queryByRole('table')).not.toBeInTheDocument();

    rerender(<LiveTraces traces={traces} />);
    expect(screen.getByText('1–10 of 21')).toBeInTheDocument();
    expect(screen.getByText('GET /calls/1')).toBeInTheDocument();
  });

  it('keeps a valid page across a refresh', () => {
    const { rerender } = renderWithProviders(<LiveTraces traces={traces} />);
    selectPage(2);

    rerender(<LiveTraces traces={traces.slice(1)} />);

    expect(screen.getByText('11–20 of 20')).toBeInTheDocument();
    expect(screen.getByText('GET /calls/12')).toBeInTheDocument();
    expect(screen.getByText('GET /calls/21')).toBeInTheDocument();
  });
});
