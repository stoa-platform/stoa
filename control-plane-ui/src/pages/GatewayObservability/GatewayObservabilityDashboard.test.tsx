import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import * as router from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { useAuth } from '../../contexts/AuthContext';
import { apiService } from '../../services/api';
import { createAuthMock } from '../../test/helpers';
import type { AggregatedMetrics } from '../../types';
import { observabilityPath } from '../../utils/navigation';
import { GatewayObservabilityDashboard } from './GatewayObservabilityDashboard';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));
vi.mock('../../services/api', () => ({
  apiService: { getGatewayAggregatedMetrics: vi.fn(), getMetricScalar: vi.fn() },
}));
vi.mock(import('react-router-dom'), async (importOriginal) => ({ ...(await importOriginal()) }));

const getGatewayMetrics = vi.mocked(apiService.getGatewayAggregatedMetrics);
const getApdex = vi.mocked(apiService.getMetricScalar);
const mockUseAuth = vi.mocked(useAuth);

const metrics: AggregatedMetrics = {
  overall_status: 'healthy',
  health: {
    total_gateways: 20,
    online: 14,
    degraded: 3,
    offline: 2,
    maintenance: 1,
    health_percentage: 70,
  },
  sync: {
    total_deployments: 50,
    synced: 30,
    pending: 8,
    syncing: 5,
    drifted: 4,
    error: 2,
    deleting: 1,
    sync_percentage: 60,
  },
};

const apdex = 0.96;

const dashboard = <GatewayObservabilityDashboard />;

function renderDashboard() {
  return render(dashboard, { wrapper: router.MemoryRouter });
}

async function renderSettledDashboard() {
  await act(async () => {
    renderDashboard();
  });
}

async function advanceRefreshClock(milliseconds: number) {
  await act(async () => {
    await vi.advanceTimersByTimeAsync(milliseconds);
  });
}

function expectMetricsRequests(count: number) {
  expect(getGatewayMetrics).toHaveBeenCalledTimes(count);
  expect(getApdex).toHaveBeenCalledTimes(count);
}

describe('GatewayObservabilityDashboard', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.resetAllMocks();
    mockUseAuth.mockReturnValue(createAuthMock('cpi-admin'));
    getGatewayMetrics.mockResolvedValue(metrics);
    getApdex.mockResolvedValue(apdex);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('keeps the skeletons visible until both requests settle', async () => {
    const gatewayResponse = Promise.resolve(metrics);
    getGatewayMetrics.mockReturnValueOnce(gatewayResponse);
    let resolveApdex!: (value: number) => void;
    getApdex.mockReturnValueOnce(
      new Promise<number>((resolve) => {
        resolveApdex = resolve;
      })
    );

    const { container } = renderDashboard();
    await act(() => gatewayResponse);

    expectMetricsRequests(1);
    expect(container.querySelector('div[aria-hidden="true"]')).toBeInTheDocument();
    expect(screen.queryByText('Deployment Sync Status')).toBeNull();
    expect(screen.queryByText('No metrics data available')).toBeNull();

    await act(async () => {
      resolveApdex(apdex);
    });

    expect(container.querySelector('div[aria-hidden="true"]')).toBeNull();
    expect(screen.getByText('Deployment Sync Status')).toBeInTheDocument();
  });

  it('shows the metrics in their labeled cards and progress indicators', async () => {
    await renderSettledDashboard();

    const health = within(
      screen.getByRole('heading', { name: 'Gateway Health', level: 2 }).parentElement!
    );
    const sync = within(
      screen.getByRole('heading', { name: 'Deployment Sync Status' }).parentElement!
    );

    expect(within(health.getByLabelText('Total')).getByText('20')).toBeVisible();
    expect(within(health.getByLabelText('Online')).getByText('14')).toBeVisible();
    expect(within(health.getByLabelText('Degraded')).getByText('3')).toBeVisible();
    expect(within(health.getByLabelText('Offline')).getByText('2')).toBeVisible();
    expect(within(health.getByLabelText('Maintenance')).getByText('1')).toBeVisible();
    expect(within(sync.getByLabelText('Total')).getByText('50')).toBeVisible();
    expect(within(sync.getByLabelText('Synced')).getByText('30')).toBeVisible();
    expect(within(sync.getByLabelText('Pending')).getByText('8')).toBeVisible();
    expect(within(sync.getByLabelText('Syncing')).getByText('5')).toBeVisible();
    expect(within(sync.getByLabelText('Drifted')).getByText('4')).toBeVisible();
    expect(within(sync.getByLabelText('Error')).getByText('2')).toBeVisible();
    expect(within(sync.getByLabelText('Deleting')).getByText('1')).toBeVisible();
    expect(screen.getByText('Gateway Health', { selector: 'p' }).parentElement).toHaveTextContent(
      '70%'
    );
    expect(screen.getByText('Sync Coverage').parentElement).toHaveTextContent('60%');
  });

  it('shows zero deleting deployments when the API omits the count', async () => {
    const { deleting: _deleting, ...sync } = metrics.sync;
    getGatewayMetrics.mockResolvedValueOnce({ ...metrics, sync } as AggregatedMetrics);

    await renderSettledDashboard();

    expect(within(screen.getByLabelText('Deleting')).getByText('0')).toBeVisible();
  });

  it.each([
    ['healthy', 'HEALTHY'],
    ['degraded', 'DEGRADED'],
    ['critical', 'CRITICAL'],
    ['unknown', 'UNKNOWN'],
  ])('shows %s status as %s', async (overall_status, label) => {
    getGatewayMetrics.mockResolvedValueOnce({ ...metrics, overall_status });

    await renderSettledDashboard();

    expect(screen.getByText(label)).toBeVisible();
  });

  // The dashboard currently throws when it receives an unrecognized status.
  it.fails('shows UNKNOWN for an unrecognized gateway status', async () => {
    getGatewayMetrics.mockResolvedValueOnce({ ...metrics, overall_status: 'unrecognized' });

    await renderSettledDashboard();

    expect(screen.getByText('UNKNOWN')).toBeVisible();
  });

  it.each([
    [0.94, '0.94', 'Excellent'],
    [0.93, '0.93', 'Good'],
    [0.85, '0.85', 'Good'],
    [0.84, '0.84', 'Fair'],
    [0.7, '0.70', 'Fair'],
    [0.69, '0.69', 'Poor'],
  ])('shows APDEX %s as %s (%s)', async (apdex_score, formattedScore, label) => {
    getApdex.mockResolvedValueOnce(apdex_score);

    await renderSettledDashboard();

    expect(screen.getByText('APDEX Score')).toBeVisible();
    expect(screen.getByText(formattedScore)).toBeVisible();
    expect(screen.getByText(label)).toBeVisible();
  });

  it('shows APDEX 0.00 as Poor', async () => {
    getApdex.mockResolvedValueOnce(0);

    await renderSettledDashboard();

    expect(screen.getByText('0.00')).toBeVisible();
    expect(screen.getByText('Poor')).toBeVisible();
  });

  it('shows APDEX as unavailable when Prometheus has no score', async () => {
    getApdex.mockResolvedValueOnce(null);

    await renderSettledDashboard();

    expect(getApdex).toHaveBeenCalledWith('slo:apdex:platform_score');
    const card = screen.getByText('APDEX Score').parentElement!;
    expect(within(card).getByText('—')).toBeVisible();
    expect(within(card).getByText('Unavailable')).toBeVisible();
    expect(screen.queryByText('0.92')).toBeNull();
  });

  it('shows no percentage when there is nothing to measure', async () => {
    getGatewayMetrics.mockResolvedValueOnce({
      ...metrics,
      health: { ...metrics.health, total_gateways: 0, health_percentage: 0 },
      sync: { ...metrics.sync, total_deployments: 0, sync_percentage: 0 },
    });

    await renderSettledDashboard();

    expect(screen.getAllByText('Unavailable')).toHaveLength(2);
    expect(screen.queryByText('0%')).toBeNull();
  });

  it('keeps gateway metrics and marks APDEX unavailable when its query fails', async () => {
    getApdex.mockRejectedValueOnce(new Error('Prometheus unavailable'));

    await renderSettledDashboard();

    expect(screen.getByText('HEALTHY')).toBeVisible();
    expect(within(screen.getByLabelText('Online')).getByText('14')).toBeVisible();
    expect(screen.getByText('Unavailable')).toBeVisible();
    expect(screen.queryByText('0.92')).toBeNull();
    expect(screen.queryByRole('button', { name: '×' })).toBeNull();
    expect(screen.queryByText('No metrics data available')).toBeNull();
  });

  it.each([
    ['gateway-detail-marker', { response: { data: { detail: 'gateway-detail-marker' } } }],
    ['gateway-error-marker', new Error('gateway-error-marker')],
  ])('shows a dismissible generic banner for %s on initial load', async (marker, error) => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    getGatewayMetrics.mockRejectedValueOnce(error);

    await renderSettledDashboard();

    expect(consoleError.mock.calls).toEqual([['Failed to load gateway aggregated metrics']]);
    expect(screen.getByText('Failed to load metrics')).toBeVisible();
    expect(document.body).not.toHaveTextContent(marker);
    expect(screen.getByText('No metrics data available')).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: '×' }));

    expect(screen.queryByText('Failed to load metrics')).toBeNull();
    expect(screen.getByText('No metrics data available')).toBeVisible();
  });

  it('keeps gateway metrics and updates APDEX on refresh failure, then recovers on retry', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    await renderSettledDashboard();
    const refresh = screen.getByRole('button', { name: 'Refresh' });
    getGatewayMetrics.mockRejectedValueOnce({
      response: { data: { detail: 'gateway-refresh-marker' } },
    });
    getApdex.mockResolvedValueOnce(0.81);

    await act(async () => {
      fireEvent.click(refresh);
    });

    expectMetricsRequests(2);
    expect(consoleError.mock.calls).toEqual([['Failed to load gateway aggregated metrics']]);
    expect(screen.getByText('Failed to load metrics')).toBeVisible();
    expect(document.body).not.toHaveTextContent('gateway-refresh-marker');
    expect(screen.getByText('HEALTHY')).toBeVisible();
    expect(within(screen.getByLabelText('Online')).getByText('14')).toBeVisible();
    expect(screen.getByText('0.81')).toBeVisible();

    getGatewayMetrics.mockResolvedValueOnce({ ...metrics, overall_status: 'critical' });
    await act(async () => {
      fireEvent.click(refresh);
    });

    expectMetricsRequests(3);
    expect(screen.queryByText('Failed to load metrics')).toBeNull();
    expect(screen.getByText('CRITICAL')).toBeVisible();
    expect(screen.getByText('0.96')).toBeVisible();
  });

  it('refreshes both metrics and displays their updated values', async () => {
    await renderSettledDashboard();
    getGatewayMetrics.mockResolvedValueOnce({ ...metrics, overall_status: 'critical' });
    getApdex.mockResolvedValueOnce(0.81);

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    });

    expectMetricsRequests(2);
    expect(screen.getByText('CRITICAL')).toBeVisible();
    expect(screen.getByText('0.81')).toBeVisible();
  });

  // Manual refresh currently bypasses the authentication readiness check.
  it.fails('does not request metrics on manual refresh before auth is ready', async () => {
    mockUseAuth.mockReturnValue({ ...createAuthMock('cpi-admin'), isReady: false });
    await renderSettledDashboard();

    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    });

    expectMetricsRequests(0);
  });

  it('starts loading when auth becomes ready and pauses auto-refresh when it is no longer ready', async () => {
    const auth = createAuthMock('cpi-admin');
    mockUseAuth.mockReturnValue({ ...auth, isReady: false });
    const { rerender } = renderDashboard();

    await advanceRefreshClock(60_000);
    expectMetricsRequests(0);

    mockUseAuth.mockReturnValue(auth);
    await act(async () => {
      rerender(<GatewayObservabilityDashboard />);
    });

    expectMetricsRequests(1);
    expect(screen.getByText('HEALTHY')).toBeVisible();

    mockUseAuth.mockReturnValue({ ...auth, isReady: false });
    rerender(<GatewayObservabilityDashboard />);
    await advanceRefreshClock(60_000);
    expectMetricsRequests(1);
  });

  it('auto-refreshes every 30 seconds and stops on unmount', async () => {
    const { unmount } = renderDashboard();

    await advanceRefreshClock(29_999);
    expectMetricsRequests(1);
    await advanceRefreshClock(1);
    expectMetricsRequests(2);
    await advanceRefreshClock(30_000);
    expectMetricsRequests(3);

    unmount();
    expect(vi.getTimerCount()).toBe(0);
    await advanceRefreshClock(60_000);
    expectMetricsRequests(3);
  });

  it('offers no Grafana link while the expert screen is disabled', async () => {
    vi.spyOn(config.features, 'enableAdvancedScreens', 'get').mockReturnValue(false);
    await renderSettledDashboard();
    expect(screen.queryByRole('button', { name: 'Grafana Expert' })).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Expert Mode' })).not.toBeInTheDocument();
  });

  it.each([
    ['cpi-admin', 1],
    ['devops', 1],
    ['tenant-admin', 0],
    ['viewer', 0],
  ] as const)('offers Grafana Expert to operators only (%s)', async (role, count) => {
    vi.spyOn(config.features, 'enableAdvancedScreens', 'get').mockReturnValue(true);
    mockUseAuth.mockReturnValue(createAuthMock(role));
    await renderSettledDashboard();
    expect(screen.queryAllByRole('button', { name: 'Grafana Expert' })).toHaveLength(count);
  });

  it('opens the Gateway Overview dashboard from Grafana Expert', async () => {
    vi.spyOn(config.features, 'enableAdvancedScreens', 'get').mockReturnValue(true);
    const navigate = vi.fn();
    vi.spyOn(router, 'useNavigate').mockReturnValue(navigate);
    await renderSettledDashboard();

    fireEvent.click(screen.getByRole('button', { name: 'Grafana Expert' }));

    expect(navigate).toHaveBeenCalledExactlyOnceWith(
      observabilityPath(`${config.services.grafana.url}/d/stoa-gateway-overview`)
    );
  });
});
