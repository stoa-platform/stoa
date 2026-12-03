import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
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
  it('reloads deployments exactly once when the named refresh button is clicked', async () => {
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

    const listDeployments = vi.fn(() => HttpResponse.json({ items: [], total: 0 }));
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

    expect(await screen.findByText('No deployments found')).toBeVisible();
    expect(listDeployments).toHaveBeenCalledTimes(1);

    const refresh = screen.getByRole('button', { name: /refresh deployments/i });
    expect(refresh.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    fireEvent.click(refresh);

    await waitFor(() => expect(listDeployments).toHaveBeenCalledTimes(2));
  });
});
