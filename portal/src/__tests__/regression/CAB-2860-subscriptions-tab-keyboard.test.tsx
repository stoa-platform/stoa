// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, within } from '@testing-library/react';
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

  function renderTabs() {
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

    function expectActiveTab(active: HTMLElement) {
      expect(tabs.getAllByRole('tab', { selected: true })).toEqual([active]);
      for (const tab of [serversTab, toolsTab, apiTab]) {
        expect(tab).toHaveAttribute('tabindex', tab === active ? '0' : '-1');
      }
    }

    return { user, serversTab, toolsTab, apiTab, expectActiveTab };
  }

  it('moves focus and selection with arrows, Home and End, wrapping in both directions', () => {
    const { serversTab, toolsTab, apiTab, expectActiveTab } = renderTabs();
    serversTab.focus();
    expectActiveTab(serversTab);

    function move(from: HTMLElement, key: string, to: HTMLElement) {
      expect(fireEvent.keyDown(from, { key })).toBe(false);
      expect(to).toHaveFocus();
      expectActiveTab(to);
    }

    move(serversTab, 'ArrowRight', toolsTab);
    move(toolsTab, 'ArrowRight', apiTab);
    move(apiTab, 'ArrowRight', serversTab);
    move(serversTab, 'ArrowLeft', apiTab);
    move(apiTab, 'ArrowLeft', toolsTab);
    move(toolsTab, 'Home', serversTab);
    move(serversTab, 'End', apiTab);
  });

  it('keeps native keyboard activation and click behavior', async () => {
    const { user, serversTab, toolsTab, apiTab, expectActiveTab } = renderTabs();

    toolsTab.focus();
    expect(toolsTab).toHaveFocus();
    await user.keyboard('{Enter}');

    expectActiveTab(toolsTab);
    expect(serversTab).toHaveAttribute('aria-selected', 'false');
    expect(apiTab).toHaveAttribute('aria-selected', 'false');

    apiTab.focus();
    await user.keyboard(' ');
    expectActiveTab(apiTab);

    await user.click(serversTab);
    expectActiveTab(serversTab);
    expect(fireEvent.keyDown(serversTab, { key: 'Tab' })).toBe(true);
    expect(fireEvent.keyDown(serversTab, { key: 'ArrowDown' })).toBe(true);
    expectActiveTab(serversTab);
  });
});
