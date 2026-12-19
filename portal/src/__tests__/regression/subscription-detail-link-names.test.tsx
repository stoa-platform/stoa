// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SubscriptionsList } from '../../components/usage/SubscriptionsList';
import { renderWithProviders } from '../../test/helpers';
import type { ActiveSubscription } from '../../types';

const subscription: ActiveSubscription = {
  id: 'sub-1',
  tool_id: 'tool-1',
  tool_name: 'list-apis',
  status: 'active',
  created_at: '2026-02-01T12:00:00Z',
  last_used_at: null,
  call_count_total: 25,
};

describe('Subscription detail links', () => {
  it('names each link after its tool and points to the matching server', () => {
    const secondSubscription: ActiveSubscription = {
      ...subscription,
      id: 'sub-2',
      tool_id: 'tool-2',
      tool_name: 'get-api',
      status: 'suspended',
      call_count_total: 7,
    };

    renderWithProviders(<SubscriptionsList subscriptions={[subscription, secondSubscription]} />);

    const listApis = screen.getByRole('link', { name: 'View list-apis details' });
    const getApi = screen.getByRole('link', { name: 'View get-api details' });

    expect(listApis).toHaveAttribute('href', '/servers/tool-1');
    expect(getApi).toHaveAttribute('href', '/servers/tool-2');
    expect(listApis).toHaveClass('focus-visible:opacity-100');
    expect(getApi).toHaveClass('focus-visible:opacity-100');
  });
});
