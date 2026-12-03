// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { MySubscriptions } from '../../pages/subscriptions/MySubscriptions';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('tenant-admin'),
}));

vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

const server = setupServer(
  http.get('*/v1/mcp/subscriptions', () => HttpResponse.json({ items: [] })),
  http.get('*/mcp/v1/subscriptions', () => HttpResponse.json({ subscriptions: [] })),
  http.get('*/v1/subscriptions/my', () => HttpResponse.json({ items: [] }))
);

describe('regression/CAB-2860', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('selects only the Individual Tools tab when activated with Enter', async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <ToastProvider>
        <MySubscriptions />
      </ToastProvider>
    );

    const tabs = within(screen.getByRole('tablist', { name: 'Subscription tabs' }));
    const serversTab = tabs.getByRole('tab', { name: /^MCP Servers\b/ });
    const toolsTab = tabs.getByRole('tab', { name: /^Individual Tools\b/ });
    const apiTab = tabs.getByRole('tab', { name: /^API Subscriptions\b/ });
    expect(tabs.getAllByRole('tab', { selected: true })).toEqual([serversTab]);

    toolsTab.focus();
    expect(toolsTab).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(tabs.getAllByRole('tab', { selected: true })).toEqual([toolsTab]);
    expect(serversTab).toHaveAttribute('aria-selected', 'false');
    expect(apiTab).toHaveAttribute('aria-selected', 'false');
  });
});
