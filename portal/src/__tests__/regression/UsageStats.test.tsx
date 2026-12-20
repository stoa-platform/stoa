// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { UsageStats } from '../../components/tools/UsageStats';
import { renderWithProviders } from '../../test/helpers';

describe('regression/UsageStats', () => {
  it.each([
    { scenario: 'stats are missing', stats: undefined },
    { scenario: 'stats are empty', stats: {} },
    { scenario: 'the monthly count is zero', stats: { callsThisMonth: 0 } },
  ])('shows the empty state without a stray zero when $scenario', ({ stats }) => {
    renderWithProviders(<UsageStats stats={stats} />);

    expect(screen.getByText('No usage data available yet')).toBeInTheDocument();
    expect(screen.queryByText('0')).not.toBeInTheDocument();
    expect(screen.queryByText('Daily usage (last 7 days)')).not.toBeInTheDocument();
  });

  it('shows the cards and daily chart after the first call', () => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth: 1 }} />);

    expect(screen.queryByText('No usage data available yet')).not.toBeInTheDocument();
    expect(screen.getByText('Calls this month')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.getByText('Avg. latency')).toBeInTheDocument();
    expect(screen.getByText('Success rate')).toBeInTheDocument();
    expect(screen.getByText('Last called')).toBeInTheDocument();
    expect(screen.getByText('Daily usage (last 7 days)')).toBeInTheDocument();
    expect(screen.getAllByTitle(/^Day \d+$/)).toHaveLength(7);
  });
});
