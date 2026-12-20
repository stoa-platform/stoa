import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse, type HttpResponseResolver } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import * as environment from '../../contexts/EnvironmentContext';
import { ApiDeploymentsDashboard } from '../../pages/ApiDeployments/ApiDeploymentsDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('regression/CAB-2866', () => {
  function renderDashboard(listDeployments: HttpResponseResolver) {
    const activeConfig = {
      name: 'dev',
      label: 'Development',
      mode: 'full',
      color: 'green',
    } as const;
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.spyOn(environment, 'useEnvironment').mockReturnValue({
      activeEnvironment: 'dev',
      activeConfig,
      environments: [activeConfig],
      endpoints: null,
      switchEnvironment: vi.fn(),
      loading: false,
      error: null,
    });

    const deploymentsUrl = `${config.api.baseUrl}/v1/admin/deployments`;
    server.use(
      http.get(deploymentsUrl, listDeployments),
      http.get(`${deploymentsUrl}/status`, () =>
        HttpResponse.json({
          synced: 0,
          pending: 0,
          drifted: 0,
          error: 0,
          syncing: 0,
          deleting: 0,
          total: 0,
        })
      )
    );

    renderWithProviders(
      <ToastProvider>
        <ApiDeploymentsDashboard />
      </ToastProvider>
    );
  }

  it('reloads deployments exactly once when the named refresh button is clicked', async () => {
    const listDeployments = vi.fn(() => HttpResponse.json({ items: [], total: 0 }));
    renderDashboard(listDeployments);

    expect(await screen.findByText('No deployments found')).toBeVisible();
    expect(listDeployments).toHaveBeenCalledTimes(1);

    const refresh = screen.getByRole('button', { name: /refresh deployments/i });
    expect(refresh.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    fireEvent.click(refresh);

    await waitFor(() => expect(listDeployments).toHaveBeenCalledTimes(2));
  });

  it('returns to the last available page when deployments shrink', async () => {
    const deployments = Array.from({ length: 21 }, (_, i) => ({
      id: String(i + 1),
      desired_state: { api_name: `API ${i + 1}` },
      sync_status: 'synced',
    }));
    const pages: number[] = [];
    renderDashboard(({ request }) => {
      const params = new URL(request.url).searchParams;
      const page = Number(params.get('page'));
      const size = Number(params.get('page_size'));
      pages.push(page);
      return HttpResponse.json({
        items: deployments.slice((page - 1) * size, page * size),
        total: deployments.length,
      });
    });

    fireEvent.click(await screen.findByRole('button', { name: 'Next' }));
    expect(await screen.findByText('API 21')).toBeVisible();
    deployments.pop();
    fireEvent.click(screen.getByRole('button', { name: /refresh deployments/i }));

    expect(await screen.findByText('API 1')).toBeVisible();
    expect(screen.getAllByText(/^API \d+$/)).toHaveLength(20);
    expect(pages).toEqual([1, 2, 2, 1]);
  });
});
