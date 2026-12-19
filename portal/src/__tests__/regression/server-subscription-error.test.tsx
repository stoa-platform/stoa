// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { Route, Routes } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { ServerDetailPage } from '../../pages/servers/ServerDetailPage';
import {
  createAuthMock,
  mockMCPServer,
  mockServerSubscription,
  renderWithProviders,
} from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const server = mockMCPServer();
const api = setupServer(http.get(`*/v1/mcp/servers/${server.id}`, () => HttpResponse.json(server)));
const subscribeButton = { name: 'Subscribe & Get API Key' };

function renderPage(subscriptions: Response) {
  api.use(http.get('*/v1/mcp/subscriptions', () => subscriptions));
  renderWithProviders(
    <Routes>
      <Route path="/servers/:serverId" element={<ServerDetailPage />} />
    </Routes>,
    { route: `/servers/${server.id}` }
  );
}

describe('regression/server subscription lookup', () => {
  beforeAll(() => api.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue({ ...createAuthMock('tenant-admin'), register: vi.fn() });
  });
  afterEach(() => api.resetHandlers());
  afterAll(() => api.close());

  it('shows an error and hides the subscribe button when the lookup fails', async () => {
    renderPage(HttpResponse.error());

    expect(await screen.findByText('Failed to load server subscriptions')).toBeInTheDocument();
    expect(screen.queryByRole('button', subscribeButton)).not.toBeInTheDocument();
  });

  it('offers a subscription when the lookup returns an empty list', async () => {
    renderPage(HttpResponse.json({ items: [] }));

    expect(await screen.findByRole('button', subscribeButton)).toBeInTheDocument();
  });

  it('shows the pending badge and hides the subscribe button for a pending subscription', async () => {
    const pending = mockServerSubscription({
      server_id: server.id,
      status: 'pending',
      tool_access: [],
    });
    renderPage(HttpResponse.json({ items: [pending] }));

    expect(await screen.findByText('Pending')).toBeInTheDocument();
    expect(screen.queryByRole('button', subscribeButton)).not.toBeInTheDocument();
  });
});
