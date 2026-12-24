// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../config';
import { useAuth } from '../contexts/AuthContext';
import { useGatewayPlatformInfo } from '../hooks/useGatewayStatus';
import { useGatewayHealthSummary, useGatewayInstances } from '../hooks/usePlatformMetrics';
import { createAuthMock, mockGatewayInstance, renderWithProviders } from '../test/helpers';
import type { GatewayInstance, GatewayInstanceStatus } from '../types';
import GatewayStatus from './GatewayStatus';

vi.mock('../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

vi.mock('../hooks/useGatewayStatus', () => ({
  useGatewayPlatformInfo: vi.fn(),
}));

vi.mock('../hooks/usePlatformMetrics', () => ({
  useGatewayHealthSummary: vi.fn(),
  useGatewayInstances: vi.fn(),
}));

const mockHealthSummary = vi.mocked(useGatewayHealthSummary, { partial: true });
const mockInstances = vi.mocked(useGatewayInstances, { partial: true });
const refetchHealthSummary = vi.fn();
const refetchInstances = vi.fn();

const gatewayQueries = [
  { name: 'the health summary', mockQuery: mockHealthSummary, refetch: refetchHealthSummary },
  { name: 'the gateway instances', mockQuery: mockInstances, refetch: refetchInstances },
];

function kongGateway(name: string, displayName: string, status: GatewayInstanceStatus) {
  return mockGatewayInstance({
    id: name,
    name,
    display_name: displayName,
    status,
    gateway_type: 'kong',
  });
}

const primaryGateway = kongGateway('primary', 'Primary Gateway', 'online');
const standbyGateway = kongGateway('standby', 'Standby Gateway', 'online');
const offlineGateway = kongGateway('offline', 'Offline Gateway', 'offline');
const degradedGateway = kongGateway('degraded', 'Degraded Gateway', 'degraded');
const gateways = [primaryGateway, standbyGateway, offlineGateway];

function mockGatewayList(items: GatewayInstance[]) {
  mockInstances.mockReturnValue({
    data: { items, total: items.length, page: 1, page_size: 20 },
    isLoading: false,
    error: null,
    refetch: refetchInstances,
  });
}

function renderGatewayStatus() {
  return renderWithProviders(<GatewayStatus />, { route: '/gateway' });
}

describe('GatewayStatus', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    config.features.enableAdvancedScreens = false;
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(useGatewayPlatformInfo).mockReturnValue({
      isLoading: false,
      error: null,
      gatewayComponent: null,
      healthSummary: null,
      externalLinks: null,
      events: [],
    });
    mockHealthSummary.mockReturnValue({
      isLoading: false,
      error: null,
      refetch: refetchHealthSummary,
    });
    mockGatewayList(gateways);
  });

  it.each(gatewayQueries)('hides the gateway list while $name loads', ({ mockQuery }) => {
    mockQuery.mockReturnValue({ isLoading: true, error: null });

    renderGatewayStatus();

    expect(screen.queryByText(primaryGateway.display_name)).not.toBeInTheDocument();
    expect(screen.queryByText('No gateways registered yet.')).not.toBeInTheDocument();
  });

  it.each(gatewayQueries)('offers a retry when $name fails', ({ mockQuery, refetch }) => {
    mockQuery.mockReturnValue({ isLoading: false, error: new Error('Request failed'), refetch });

    renderGatewayStatus();

    expect(screen.getByText('Failed to load gateway status')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

    expect(refetchHealthSummary).toHaveBeenCalledTimes(1);
    expect(refetchInstances).toHaveBeenCalledTimes(1);
  });

  it('includes the degraded count in the summary when a gateway is degraded', () => {
    mockGatewayList([...gateways, degradedGateway]);

    renderGatewayStatus();

    expect(screen.getByText('4 gateways — 2 online, 1 offline, 1 degraded')).toBeVisible();
  });

  it('omits the degraded count from the summary when no gateway is degraded', () => {
    renderGatewayStatus();

    expect(screen.getByText('3 gateways — 2 online, 1 offline')).toBeVisible();
  });

  it('refetches both queries when Refresh is clicked', () => {
    renderGatewayStatus();

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));

    expect(refetchHealthSummary).toHaveBeenCalledTimes(1);
    expect(refetchInstances).toHaveBeenCalledTimes(1);
  });

  it('shows one card with a visible name for each gateway instance', () => {
    renderGatewayStatus();

    const grid = screen.getByTestId('gateway-cards-grid');
    expect(grid.children).toHaveLength(gateways.length);
    for (const gateway of gateways) {
      const card = within(grid).getByTestId(`gateway-card-${gateway.id}`);
      expect(within(card).getByText(gateway.display_name)).toBeVisible();
    }
  });

  it('shows the empty state without any gateway cards', () => {
    mockGatewayList([]);

    renderGatewayStatus();

    expect(screen.getByText('No gateways registered yet.')).toBeVisible();
    expect(screen.queryByTestId('gateway-cards-grid')).not.toBeInTheDocument();
  });

  it.each([
    ['cpi-admin', true],
    ['devops', true],
    ['tenant-admin', false],
    ['viewer', false],
  ] as const)('shows only the advanced links that open for %s', (role, isOperator) => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
    config.features.enableAdvancedScreens = true;

    renderGatewayStatus();

    expect(screen.getByRole('button', { name: 'Gateway metrics' })).toBeVisible();
    expect(screen.getByRole('button', { name: 'Logs Explorer' })).toBeVisible();
    for (const name of ['Prometheus', 'View Alerts', 'View Benchmarks']) {
      expect(screen.queryAllByRole('button', { name })).toHaveLength(isOperator ? 1 : 0);
    }
  });

  it('hides the links to advanced screens while they are disabled', () => {
    renderGatewayStatus();

    expect(screen.getByRole('button', { name: 'Gateway metrics' })).toBeVisible();
    for (const name of ['Prometheus', 'Logs Explorer', 'View Alerts', 'View Benchmarks']) {
      expect(screen.queryByRole('button', { name })).not.toBeInTheDocument();
    }
  });
});
