// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { APIComparePage } from '../../pages/api-compare/APIComparePage';
import { AuditLogPage } from '../../pages/audit-log/AuditLogPage';
import { DiscoverPage } from '../../pages/discover/DiscoverPage';
import { FavoritesPage } from '../../pages/favorites/FavoritesPage';
import { MCPServersPage } from '../../pages/servers/MCPServersPage';
import { MySubscriptions } from '../../pages/subscriptions/MySubscriptions';
import { UsagePage } from '../../pages/usage/UsagePage';
import { createAuthMock, mockMCPServer, renderWithProviders } from '../../test/helpers';

const auth = createAuthMock('viewer');
vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'prod' }),
}));

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn() }),
}));

// Every endpoint fails unless a test says otherwise
const server = setupServer(http.all('*', () => new HttpResponse(null, { status: 503 })));
const statText = (id: string) => screen.getByTestId(id).querySelector('.text-2xl')?.textContent;

describe('regression/portal explicit load errors', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('says favorites failed on Discover instead of claiming there are none', async () => {
    renderWithProviders(<DiscoverPage />);

    expect(await screen.findByText('Could not load your favorites.')).toBeInTheDocument();
    expect(screen.queryByText(/No favorites yet/)).not.toBeInTheDocument();
  });

  it('says favorites failed on the Favorites page and retries', async () => {
    renderWithProviders(<FavoritesPage />);
    expect(await screen.findByText('Could not load your favorites.')).toBeInTheDocument();

    server.use(
      http.get('*/v1/portal/favorites', () => HttpResponse.json({ favorites: [], total: 0 }))
    );
    await userEvent.click(screen.getByRole('button', { name: 'Retry' }));

    expect(await screen.findByText('No favorites yet')).toBeInTheDocument();
  });

  it('says the audit log failed instead of showing an empty table', async () => {
    renderWithProviders(<AuditLogPage />);

    expect(await screen.findByText('Could not load the audit log.')).toBeInTheDocument();
    expect(screen.queryByText('No audit log entries found')).not.toBeInTheDocument();
  });

  it('says the comparison failed instead of showing no data', async () => {
    renderWithProviders(<APIComparePage />);
    await userEvent.type(screen.getByRole('textbox'), 'api-1{enter}api-2{enter}');

    expect(await screen.findByText('Could not compare these APIs.')).toBeInTheDocument();
    expect(screen.queryByText('No comparison data available')).not.toBeInTheDocument();
  });

  it('shows dashes and an error, not zeros, when subscriptions fail', async () => {
    renderWithProviders(<MySubscriptions />);
    expect(await screen.findByText('Failed to load server subscriptions')).toBeInTheDocument();

    expect(statText('subscriptions-active-count')).toBe('—');
    expect(statText('subscriptions-server-count')).toBe('—');
    expect(statText('subscriptions-usage-count')).toBe('—');

    await userEvent.click(screen.getByTestId('subscriptions-tab-apis'));
    expect(screen.getByText('Could not load your API subscriptions.')).toBeInTheDocument();
    expect(screen.queryByText('No API subscriptions')).not.toBeInTheDocument();
  });

  it('keeps real zeros when subscriptions load empty', async () => {
    server.use(
      http.get('*/v1/mcp/subscriptions', () => HttpResponse.json({ items: [] })),
      http.get('*/v1/subscriptions/my', () => HttpResponse.json({ items: [] })),
      http.get('*/subscriptions', () => HttpResponse.json({ subscriptions: [] }))
    );
    renderWithProviders(<MySubscriptions />);
    await screen.findByText('No Server Subscriptions');

    expect(statText('subscriptions-active-count')).toBe('0');
    expect(statText('subscriptions-usage-count')).toBe('0');
  });

  it('hides the usage chart and top tools when the summary fails', async () => {
    renderWithProviders(<UsagePage />);

    expect(await screen.findByTestId('usage-summary-error')).toHaveTextContent(
      'Usage data unavailable.'
    );
    expect(screen.queryByText('No tools used yet')).not.toBeInTheDocument();
  });

  it('warns that subscription badges are missing on the AI tools list', async () => {
    server.use(
      http.get('*/v1/mcp/servers', () =>
        HttpResponse.json({ servers: [mockMCPServer()], total_count: 1 })
      )
    );
    renderWithProviders(<MCPServersPage />);

    expect(await screen.findByText('Could not load your subscription status.')).toBeInTheDocument();
  });
});
