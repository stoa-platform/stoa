// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SubscriptionCard } from '../../components/subscriptions/SubscriptionCard';
import { renderWithProviders } from '../../test/helpers';
import type { APISubscription } from '../../types';

function renderCard(dailyLimit: number) {
  const subscription: APISubscription = {
    id: 'sub-1',
    applicationId: 'app-1',
    apiId: 'api-1',
    status: 'active',
    createdAt: '2026-01-15T10:00:00Z',
    usage: { callsToday: 42, callsThisMonth: 42, dailyLimit, monthlyLimit: 1000 },
  };
  const { container } = renderWithProviders(<SubscriptionCard subscription={subscription} />);
  return container.querySelector('.overflow-hidden > div');
}

describe('regression/subscription-card-daily-limit', () => {
  it.each([0, -1])('shows only the call count when the daily limit is %i', (dailyLimit) => {
    const bar = renderCard(dailyLimit);

    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.queryAllByText('0')).toHaveLength(0);
    expect(screen.queryByText(/limit/)).not.toBeInTheDocument();
    expect(bar).not.toBeInTheDocument();
  });

  it('shows 42 calls and a 42% bar for a daily limit of 100', () => {
    const bar = renderCard(100);

    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.getByText('/ 100 limit')).toBeInTheDocument();
    expect(bar).toHaveStyle({ width: '42%' });
  });
});
