import { ToastProvider } from '@stoa/shared/components/Toast';
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi, type MockInstance } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import * as environment from '@/contexts/EnvironmentContext';
import { ApiDeploymentsDashboard } from '@/pages/ApiDeployments/ApiDeploymentsDashboard';
import { Deployments } from '@/pages/Deployments';
import { DriftDetection } from '@/pages/DriftDetection/DriftDetection';
import { ExternalMCPServerDetail } from '@/pages/ExternalMCPServers/ExternalMCPServerDetail';
import { ExternalMCPServersList } from '@/pages/ExternalMCPServers/ExternalMCPServersList';
import { GatewayDeploymentsDashboard } from '@/pages/GatewayDeployments/GatewayDeploymentsDashboard';
import { GuardrailsDashboard } from '@/pages/GatewayGuardrails/GuardrailsDashboard';
import { apiService } from '@/services/api';
import { externalMcpServersService } from '@/services/externalMcpServersApi';
import * as http from '@/services/http';
import {
  createAuthMock,
  mockDeployment,
  mockExternalMCPServer,
  mockTenant,
  renderWithProviders,
} from '@/test/helpers';

describe('regression/CAB-3099', () => {
  const marker = 'example-value-1';
  const failure = { message: marker, response: { data: { detail: marker } } };

  beforeEach(() => {
    vi.spyOn(console, 'error').mockImplementation(() => {});
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    const activeConfig = {
      name: 'dev',
      label: 'Development',
      mode: 'full',
      color: 'green',
    } as const;
    vi.spyOn(environment, 'useEnvironment').mockReturnValue({
      activeEnvironment: 'dev',
      activeConfig,
      environments: [activeConfig],
      endpoints: null,
      switchEnvironment: vi.fn(),
      loading: false,
      error: null,
    });
  });

  afterEach(() => {
    cleanup();
    const calls = [...vi.mocked(console.error).mock.calls, ...vi.mocked(console.warn).mock.calls];
    vi.restoreAllMocks();
    for (const call of calls) {
      expect(call).toHaveLength(1);
      expect(typeof call[0]).toBe('string');
      expect(call[0]).not.toContain(marker);
    }
  });

  async function checkRetry(request: MockInstance, operations: string[], button = /refresh/i) {
    const messages = operations.map((operation) => [`Failed to load ${operation}`]);
    await waitFor(() => expect(console.error).toHaveBeenCalledTimes(messages.length));
    expect(request).toHaveBeenCalledTimes(1);
    expect(vi.mocked(console.error).mock.calls).toEqual(expect.arrayContaining(messages));

    fireEvent.click(await screen.findByRole('button', { name: button }));
    await waitFor(() => expect(console.error).toHaveBeenCalledTimes(messages.length * 2));
    expect(request).toHaveBeenCalledTimes(2);
    const retryCalls = vi.mocked(console.error).mock.calls.slice(messages.length);
    expect(retryCalls).toEqual(expect.arrayContaining(messages));
  }

  it.each([
    { Page: ApiDeploymentsDashboard, operation: 'API deployments' },
    { Page: GatewayDeploymentsDashboard, operation: 'gateway deployments' },
  ])('reports $operation and summary failures on refresh', async ({ Page, operation }) => {
    const request = vi.spyOn(apiService, 'getGatewayDeployments').mockRejectedValue(failure);
    vi.spyOn(apiService, 'getDeploymentStatusSummary').mockRejectedValue(failure);
    renderWithProviders(
      <ToastProvider>
        <Page />
      </ToastProvider>
    );
    await checkRetry(request, [operation, 'deployment summary']);
  });

  it('reports trace and statistics failures on refresh', async () => {
    const request = vi.spyOn(apiService, 'getTraces').mockRejectedValue(failure);
    vi.spyOn(apiService, 'getTraceStats').mockRejectedValue(failure);
    renderWithProviders(<Deployments />);
    await checkRetry(request, ['traces', 'trace stats']);
  });

  it('reports API and historical log failures when reopening deployment details', async () => {
    vi.spyOn(http, 'openEventStream').mockReturnValue({ close: vi.fn() });
    vi.spyOn(apiService, 'getTraces').mockResolvedValue({ traces: [], total: 0 });
    vi.spyOn(apiService, 'getTraceStats').mockResolvedValue({
      total: 0,
      by_status: {},
      avg_duration_ms: 0,
      success_rate: 0,
    });
    vi.spyOn(apiService, 'getTenants').mockResolvedValue([mockTenant()]);
    vi.spyOn(apiService, 'getApis').mockRejectedValue(failure);
    vi.spyOn(apiService, 'listDeployments').mockResolvedValue({
      items: [mockDeployment()],
      total: 1,
      page: 1,
      page_size: 20,
    });
    const logs = vi.spyOn(apiService, 'getDeploymentLogs').mockRejectedValue(failure);
    renderWithProviders(
      <ToastProvider>
        <Deployments />
      </ToastProvider>
    );
    fireEvent.click(screen.getByRole('button', { name: 'Deployment History' }));
    const details = await screen.findByRole('button', { name: 'Deployment details' });
    fireEvent.click(details);
    await waitFor(() => expect(console.error).toHaveBeenCalledTimes(2));
    expect(logs).toHaveBeenCalledTimes(1);
    fireEvent.click(details);
    fireEvent.click(details);
    await waitFor(() => expect(console.error).toHaveBeenCalledTimes(3));
    expect(logs).toHaveBeenCalledTimes(2);
    expect(console.error).toHaveBeenCalledWith('Failed to load APIs');
    expect(console.error).toHaveBeenCalledWith('Failed to load deployment logs');
  });

  it('reports gateway instance and drift summary failures on retry', async () => {
    const request = vi.spyOn(apiService, 'getGatewayInstances').mockRejectedValue(failure);
    vi.spyOn(apiService, 'getGatewayDeployments').mockRejectedValue(failure);
    vi.spyOn(apiService, 'getDeploymentStatusSummary').mockRejectedValue(failure);
    renderWithProviders(
      <ToastProvider>
        <DriftDetection />
      </ToastProvider>
    );
    await checkRetry(request, ['gateway instances', 'drift summary'], /retry/i);
  });

  it('reports external MCP server list failures on refresh', async () => {
    const request = vi.spyOn(externalMcpServersService, 'listServers').mockRejectedValue(failure);
    renderWithProviders(
      <ToastProvider>
        <ExternalMCPServersList />
      </ToastProvider>
    );
    await checkRetry(request, ['external MCP servers']);
  });

  it('reports external MCP server failures when reopening the server from the list', async () => {
    const server = mockExternalMCPServer({ name: 'example', display_name: 'Example' });
    vi.spyOn(externalMcpServersService, 'listServers').mockResolvedValue({
      servers: [server],
      total_count: 1,
      page: 1,
      page_size: 20,
    });
    const request = vi.spyOn(externalMcpServersService, 'getServer').mockRejectedValue(failure);
    renderWithProviders(
      <ToastProvider>
        <Routes>
          <Route path="/external-mcp-servers/:id" element={<ExternalMCPServerDetail />} />
          <Route path="/external-mcp-servers" element={<ExternalMCPServersList />} />
        </Routes>
      </ToastProvider>,
      { route: `/external-mcp-servers/${server.id}` }
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Back to Servers' }));
    await checkRetry(request, ['external MCP server'], /^view$/i);
  });

  it('reports guardrails configuration, metrics and event failures on refresh', async () => {
    const request = vi.spyOn(apiService, 'getGuardrailsConfig').mockRejectedValue(failure);
    vi.spyOn(apiService, 'getGatewayAggregatedMetrics').mockRejectedValue(failure);
    vi.spyOn(apiService, 'getGuardrailsEvents').mockRejectedValue(failure);
    renderWithProviders(<GuardrailsDashboard />);
    await checkRetry(request, [
      'guardrails config',
      'gateway aggregated metrics',
      'guardrails events',
    ]);
  });
});
