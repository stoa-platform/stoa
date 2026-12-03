// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { MCPServersPage } from '../../pages/servers/MCPServersPage';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

const server = setupServer(
  http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [] })),
  http.get('*/v1/mcp/subscriptions', () => HttpResponse.json({ items: [] }))
);

describe('regression/CAB-2867', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('moves the pressed state from All Tools to the clicked category', async () => {
    vi.mocked(useAuth).mockReturnValue({ ...createAuthMock('tenant-admin'), register: vi.fn() });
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
