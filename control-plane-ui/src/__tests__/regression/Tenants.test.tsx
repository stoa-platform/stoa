import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { Tenants } from '../../pages/Tenants';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('cpi-admin'),
}));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/CAB-2865', () => {
  const tenantsUrl = `${config.api.baseUrl}/v1/tenants`;
  const emptyHeading = { name: 'No tenants found' };
  const loadError = /something went wrong|failed to load tenants/i;

  it('shows the error banner without the empty state when the tenants request fails', async () => {
    server.use(http.get(tenantsUrl, () => new HttpResponse(null, { status: 500 })));

    renderWithProviders(<Tenants />);

    expect(await screen.findByText(loadError)).toBeVisible();
    expect(screen.queryByRole('heading', emptyHeading)).not.toBeInTheDocument();
  });

  it('shows the empty state without an error banner when the tenants request returns an empty list', async () => {
    server.use(http.get(tenantsUrl, () => HttpResponse.json([])));

    renderWithProviders(<Tenants />);

    expect(await screen.findByRole('heading', emptyHeading)).toBeVisible();
    expect(screen.queryByText(loadError)).not.toBeInTheDocument();
  });
});
