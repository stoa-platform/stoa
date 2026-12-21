// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { DiscoverPage } from '../../pages/discover/DiscoverPage';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('viewer'),
}));

vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'prod' }),
}));

const allPages = [
  [{ id: 'all-1', name: 'Global Page 1 API' }],
  [{ id: 'all-2', name: 'Global Page 2 API' }],
];
const enterprisePages = [
  [{ id: 'ent-1', name: 'Enterprise Page 1 API' }],
  [{ id: 'ent-2', name: 'Enterprise Page 2 API' }],
];
const catalogRequests: { page: number; universe: string | null }[] = [];

const server = setupServer(
  http.get('*/v1/portal/api-universes', () =>
    HttpResponse.json([
      { id: 'enterprise', label: 'Enterprise' },
      { id: 'oasis', label: 'OASIS' },
    ])
  ),
  http.get('*/v1/portal/api-tags', () => HttpResponse.json([])),
  http.get('*/v1/portal/favorites', () => HttpResponse.json({ favorites: [], total: 0 })),
  http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [], total_count: 0 })),
  http.get('*/v1/portal/apis', ({ request }) => {
    const params = new URL(request.url).searchParams;
    const page = Number(params.get('page') ?? 1);
    const pageSize = Number(params.get('page_size') ?? 20);
    const universe = params.get('universe');
    if (pageSize === 6) return HttpResponse.json({ apis: [], total: 0, page: 1, page_size: 6 });

    catalogRequests.push({ page, universe });
    const pages = universe === 'enterprise' ? enterprisePages : universe === null ? allPages : [];
    return HttpResponse.json({
      apis: pages[page - 1] ?? [],
      total: pages.length * pageSize,
      page,
      page_size: pageSize,
    });
  })
);

describe('regression/CAB-2080', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.clearAllMocks();
    catalogRequests.length = 0;
  });
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('applies the selected universe to every catalog page and clears it on reset', async () => {
    const user = userEvent.setup();
    renderWithProviders(<DiscoverPage />, { route: '/discover' });

    expect(await screen.findByText('Global Page 2 API')).toBeVisible();
    expect(catalogRequests).toEqual([
      { page: 1, universe: null },
      { page: 2, universe: null },
    ]);

    const universeSelect = await screen.findByRole('combobox', { name: 'Universe' });
    catalogRequests.length = 0;

    await user.selectOptions(universeSelect, 'enterprise');
    expect(await screen.findByText('Enterprise Page 2 API')).toBeVisible();
    expect(screen.queryByText('Global Page 1 API')).not.toBeInTheDocument();
    expect(catalogRequests).toEqual([
      { page: 1, universe: 'enterprise' },
      { page: 2, universe: 'enterprise' },
    ]);

    catalogRequests.length = 0;
    await user.selectOptions(universeSelect, '');
    expect(await screen.findByText('Global Page 2 API')).toBeVisible();
    expect(screen.queryByText('Enterprise Page 1 API')).not.toBeInTheDocument();
    expect(catalogRequests).toEqual([
      { page: 1, universe: null },
      { page: 2, universe: null },
    ]);
  });
});
