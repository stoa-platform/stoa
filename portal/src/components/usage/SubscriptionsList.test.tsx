// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import type { ActiveSubscription } from '../../types';
import { SubscriptionsList } from './SubscriptionsList';

const subscription: ActiveSubscription = {
  id: 'sub-1',
  tool_id: 'tool-1',
  tool_name: 'list-apis',
  status: 'active',
  created_at: '2026-02-01T12:00:00Z',
  last_used_at: null,
  call_count_total: 25,
};

describe('SubscriptionsList', () => {
  it('shows the heading and hides subscription rows while loading', () => {
    renderWithProviders(<SubscriptionsList subscriptions={[subscription]} isLoading />);

    expect(screen.getByRole('heading', { name: 'Active Subscriptions' })).toBeVisible();
    expect(screen.queryByText('list-apis')).not.toBeInTheDocument();
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByText('No active subscriptions')).not.toBeInTheDocument();
  });

  it('shows an empty state and links to the tool catalog', () => {
    renderWithProviders(<SubscriptionsList subscriptions={[]} />);

    expect(screen.getByText('No active subscriptions')).toBeVisible();
    expect(screen.getByRole('link', { name: 'Browse tools →' })).toHaveAttribute(
      'href',
      '/servers'
    );
  });

  it('shows the subscription count, row details, and links', () => {
    const secondSubscription: ActiveSubscription = {
      ...subscription,
      id: 'sub-2',
      tool_id: 'tool-2',
      tool_name: 'get-api',
      status: 'suspended',
      call_count_total: 7,
    };

    renderWithProviders(<SubscriptionsList subscriptions={[subscription, secondSubscription]} />);

    const heading = screen.getByRole('heading', { name: /^Active Subscriptions/ });
    expect(within(heading).getByText('(2)')).toBeVisible();
    expect(screen.getByRole('link', { name: 'View all' })).toHaveAttribute(
      'href',
      '/subscriptions'
    );
    expect(screen.getByText('list-apis')).toBeVisible();
    expect(screen.getByText('Active')).toBeVisible();
    expect(screen.getByText('25 calls')).toBeVisible();
    expect(screen.getByText('get-api')).toBeVisible();
    expect(screen.getByText('Suspended')).toBeVisible();
    expect(screen.getByText('7 calls')).toBeVisible();
    expect(screen.getAllByText('Last used Never')).toHaveLength(2);
    expect(screen.getAllByRole('link').map((link) => link.getAttribute('href'))).toEqual([
      '/subscriptions',
      '/servers/tool-1',
      '/servers/tool-2',
    ]);
  });

  describe('last used timestamps', () => {
    beforeEach(() => {
      vi.useFakeTimers({ toFake: ['Date'] });
      vi.setSystemTime(new Date('2026-02-20T12:00:00Z'));
    });

    afterEach(() => {
      vi.useRealTimers();
    });

    it.each([
      { lastUsedAt: null, label: 'Never' },
      { lastUsedAt: undefined, label: 'Never' },
      { lastUsedAt: '2026-02-20T11:59:01Z', label: 'Just now' },
      { lastUsedAt: '2026-02-20T11:59:00Z', label: '1m ago' },
      { lastUsedAt: '2026-02-20T11:00:00Z', label: '1h ago' },
      { lastUsedAt: '2026-02-19T12:00:00Z', label: '1d ago' },
      { lastUsedAt: new Date(2026, 1, 10, 12).toISOString(), label: 'Feb 10' },
    ])('shows "$label" for $lastUsedAt', ({ lastUsedAt, label }) => {
      renderWithProviders(
        <SubscriptionsList subscriptions={[{ ...subscription, last_used_at: lastUsedAt }]} />
      );

      expect(screen.getByText(`Last used ${label}`)).toBeVisible();
    });
  });
});
