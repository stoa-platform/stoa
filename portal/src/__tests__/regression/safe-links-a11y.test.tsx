// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { Route, Routes } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../../contexts/AuthContext';
import { APIComparePage } from '../../pages/api-compare/APIComparePage';
import { APIDetail } from '../../pages/apis/APIDetail';
import { DiscoverPage } from '../../pages/discover/DiscoverPage';
import { FavoritesPage } from '../../pages/favorites/FavoritesPage';
import { NotificationsPage } from '../../pages/notifications/NotificationsPage';
import { UsagePage } from '../../pages/usage/UsagePage';
import { createAuthMock, mockAPI, renderWithProviders } from '../../test/helpers';
import { safeHref } from '../../utils/safeHref';

const session = vi.hoisted(() => ({ value: {} as Record<string, unknown> }));
vi.mock('react-oidc-context', () => ({ useAuth: () => session.value, hasAuthParams: () => false }));
vi.mock('../../contexts/AuthContext', async (original) => {
  const actual = await original<typeof import('../../contexts/AuthContext')>();
  return { ...actual, useAuth: vi.fn(() => createAuthMock('tenant-admin')) };
});
vi.mock('../../hooks/useAPIs', async (original) => ({
  ...(await original<typeof import('../../hooks/useAPIs')>()),
  useAPI: () => ({
    data: mockAPI({
      id: 'orders',
      documentation: 'javascript:alert(1)',
      endpoints: [{ method: 'GET', path: '/items', summary: 'List items' }],
    }),
  }),
}));
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'prod' }),
}));

const notification = { id: 'n1', type: 'system', title: 'Hi', message: 'm', read: true };
const favorite = { id: 'f1', item_type: 'mcp_server', item_id: 'srv/1', item_name: 'Weather' };
const date = '2026-12-01T00:00:00Z';
const server = setupServer(
  http.get('*/v1/portal/favorites', () =>
    HttpResponse.json({ favorites: [{ ...favorite, added_at: date }], total: 1 })
  ),
  http.get('*/v1/portal/notifications', () =>
    HttpResponse.json({
      notifications: [{ ...notification, created_at: date, link: 'data:text/html,x' }],
      unread_count: 0,
    })
  ),
  http.all('*', () => new HttpResponse(null, { status: 503 }))
);

describe('regression/safe links and accessibility', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it.each([
    ['https://docs.example.test/a', true],
    ['http://docs.example.test', true],
    ['/apis/1?x=1', true],
    ['javascript:alert(1)', false],
    [' java\nscript:alert(1)', false],
    ['data:text/html,x', false],
    ['//evil.test', false],
    ['/\\evil.test', false],
    ['myapp://callback', false],
    ['', false],
    [undefined, false],
  ])('safeHref(%j) allowed: %s', (value, allowed) => {
    expect(safeHref(value)).toBe(allowed ? value : undefined);
  });

  it('drops an unsafe documentation link and names the sections of an API', async () => {
    renderWithProviders(
      <Routes>
        <Route path="/apis/:id" element={<APIDetail />} />
      </Routes>,
      { route: '/apis/orders' }
    );
    const overview = await screen.findByRole('button', { name: 'Overview' });

    expect(screen.queryByRole('link', { name: 'Documentation' })).not.toBeInTheDocument();
    expect(overview).toHaveAttribute('aria-current', 'true');
    await userEvent.click(screen.getByRole('button', { name: /^Endpoints/ }));
    const endpoint = screen.getByRole('button', { name: /items/ });
    expect(endpoint).toHaveAttribute('aria-expanded', 'false');
    await userEvent.click(endpoint);
    expect(endpoint).toHaveAttribute('aria-expanded', 'true');
  });

  it('drops an unsafe notification link', async () => {
    renderWithProviders(<NotificationsPage />);
    expect(await screen.findByText('Hi')).toBeInTheDocument();
    expect(screen.queryByText('View details')).not.toBeInTheDocument();
  });

  it('links a favorite tool server to an existing route', async () => {
    renderWithProviders(<FavoritesPage />);
    const link = await screen.findByRole('link', { name: 'Weather' });
    expect(link).toHaveAttribute('href', '/servers/srv%2F1');
  });

  it('exposes the state of toggles and names icon buttons', async () => {
    const { unmount } = renderWithProviders(<DiscoverPage />);
    const grouped = screen.getByRole('button', { name: 'Grouped by category' });
    expect(grouped).toHaveAttribute('aria-pressed', 'false');
    await userEvent.click(grouped);
    expect(grouped).toHaveAttribute('aria-pressed', 'true');
    unmount();

    const usage = renderWithProviders(<UsagePage />);
    expect(await screen.findByRole('button', { name: /^today$/i })).toHaveAttribute('aria-pressed');
    usage.unmount();

    renderWithProviders(<APIComparePage />);
    await userEvent.type(screen.getByRole('textbox'), 'api-1{enter}');
    expect(screen.getByRole('button', { name: 'Remove api-1' })).toBeInTheDocument();
  });

  it('keeps the role of a user whose token uses base64url characters', async () => {
    const { useAuth: realUseAuth } = await vi.importActual<
      typeof import('../../contexts/AuthContext')
    >('../../contexts/AuthContext');
    const claims = JSON.stringify({ realm_access: { roles: ['devops'] }, org: '???>>>éé' });
    const payload = Buffer.from(claims).toString('base64url');
    expect(payload).toMatch(/[-_]/);
    session.value = {
      isAuthenticated: true,
      user: { profile: { sub: 'u1' }, access_token: `h.${payload}.s` },
      events: { addAccessTokenExpired: vi.fn(), removeAccessTokenExpired: vi.fn() },
    };
    const Roles = () => <p>roles: {realUseAuth().user?.roles.join()}</p>;
    render(
      <AuthProvider>
        <Roles />
      </AuthProvider>
    );
    await waitFor(() => expect(screen.getByText('roles: devops')).toBeInTheDocument());
  });
});
