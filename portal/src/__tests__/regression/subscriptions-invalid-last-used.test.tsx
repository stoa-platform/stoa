// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { SubscriptionsList } from '../../components/usage/SubscriptionsList';
import { renderWithProviders } from '../../test/helpers';
import type { ActiveSubscription } from '../../types';

it('shows an em dash for an invalid last-used timestamp', () => {
  const subscription: ActiveSubscription = {
    id: 'sub-1',
    tool_id: 'tool-1',
    tool_name: 'list-apis',
    status: 'active',
    created_at: '2026-02-01T12:00:00Z',
    last_used_at: 'not-a-date',
    call_count_total: 25,
  };

  renderWithProviders(<SubscriptionsList subscriptions={[subscription]} />);

  expect(screen.getByText('Last used —')).toBeVisible();
});
