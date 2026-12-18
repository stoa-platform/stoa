import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { AdminAccessRequests } from '../../pages/AdminAccessRequests';
import { createAuthMock, renderWithProviders, type PersonaRole } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const endpoint = `${config.api.baseUrl}/v1/admin/access-requests`;
const emptyMessage = 'No access requests found';
const request = {
  id: 'request-1',
  email: 'alex@example.com',
  status: 'pending',
  created_at: '2026-01-01T00:00:00Z',
};

function success() {
  return HttpResponse.json({ data: [request], total: 1, page: 1, limit: 25 });
}

function failure() {
  return new HttpResponse(null, { status: 500 });
}

function renderPage(role: PersonaRole = 'cpi-admin') {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
  return renderWithProviders(<AdminAccessRequests />);
}

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('regression/access-requests-error', () => {
  it('shows a retryable alert instead of an empty list on initial failure', async () => {
    server.use(http.get(endpoint, failure));
    renderPage();

    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Failed to load access requests');
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeVisible();
    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument();
  });

  it('clears the alert and shows rows when Retry succeeds', async () => {
    const user = userEvent.setup();
    server.use(http.get(endpoint, failure, { once: true }), http.get(endpoint, success));
    renderPage();

    await user.click(await screen.findByRole('button', { name: 'Retry' }));

    expect(await screen.findByRole('cell', { name: request.email })).toBeVisible();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps cached rows visible when a background refresh fails', async () => {
    server.use(http.get(endpoint, success));
    const { queryClient } = renderPage();
    expect(await screen.findByRole('cell', { name: request.email })).toBeVisible();

    server.use(http.get(endpoint, failure));
    await queryClient.invalidateQueries({ queryKey: ['access-requests'] });

    expect(await screen.findByRole('alert')).toBeVisible();
    expect(screen.getByRole('cell', { name: request.email })).toBeVisible();
  });

  it('shows the empty state after a successful empty response', async () => {
    server.use(
      http.get(endpoint, () => HttpResponse.json({ data: [], total: 0, page: 1, limit: 25 }))
    );
    renderPage();

    expect(await screen.findByText(emptyMessage)).toBeVisible();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it.each<PersonaRole>(['tenant-admin', 'devops', 'viewer'])(
    'denies %s without requesting the list',
    async (role) => {
      const listRequests = vi.fn(success);
      server.use(http.get(endpoint, listRequests));
      const { queryClient } = renderPage(role);

      expect(await screen.findByRole('heading', { name: 'Access Denied' })).toBeVisible();
      expect(queryClient.isFetching()).toBe(0);
      expect(listRequests).not.toHaveBeenCalled();
    }
  );
});
