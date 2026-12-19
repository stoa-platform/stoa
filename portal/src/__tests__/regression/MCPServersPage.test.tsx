// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { MCPServersPage } from '../../pages/servers/MCPServersPage';
import { createAuthMock, mockServerSubscription, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const server = setupServer(
  http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [] })),
  http.get('*/v1/mcp/subscriptions', () => HttpResponse.json({ items: [] }))
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.mocked(useAuth).mockReturnValue({ ...createAuthMock('tenant-admin'), register: vi.fn() });
});
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/CAB-2867', () => {
  it('moves the pressed state from All Tools to the clicked category', async () => {
    const user = userEvent.setup();
    renderWithProviders(<MCPServersPage />);

    await screen.findByRole('heading', { name: 'No AI Tools Found' });
    const allTools = screen.getByRole('button', { name: /^All Tools/ });
    const tenantTools = screen.getByRole('button', { name: /^Tenant Tools/ });

    expect(screen.getAllByRole('button', { pressed: true })).toEqual([allTools]);
    expect(tenantTools).toHaveAttribute('aria-pressed', 'false');

    await user.click(tenantTools);

    expect(screen.getAllByRole('button', { pressed: true })).toEqual([tenantTools]);
    expect(allTools).toHaveAttribute('aria-pressed', 'false');
  });
});

describe('regression/mcp-subscription-status', () => {
  it.each([
    ['active', 'Subscribed'],
    ['pending', 'Pending'],
    ['suspended', 'Suspended'],
    ['revoked', 'Revoked'],
    ['unrecognized', 'Unknown'],
  ])('shows %s subscriptions as %s', async (status, label) => {
    const subscription = mockServerSubscription({ status });
    server.use(
      http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [subscription.server] })),
      http.get('*/v1/mcp/subscriptions', () => HttpResponse.json({ items: [subscription] }))
    );
    renderWithProviders(<MCPServersPage />);

    expect(await screen.findByText(label)).toBeInTheDocument();
    if (status !== 'pending') expect(screen.queryByText('Pending')).not.toBeInTheDocument();
  });
});
