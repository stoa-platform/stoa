// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import { UsageStats } from './UsageStats';

describe('UsageStats', () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    { scenario: 'stats are omitted', stats: undefined, text: 'Usage statistics unavailable' },
    { scenario: 'the count is omitted', stats: {}, text: 'Usage statistics unavailable' },
    {
      scenario: 'the monthly count is zero',
      stats: { callsThisMonth: 0 },
      text: 'No usage data available yet',
    },
  ])('shows "$text" when $scenario', ({ stats, text }) => {
    renderWithProviders(<UsageStats stats={stats} />);

    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.queryByText('Calls this month')).not.toBeInTheDocument();
  });

  it.each([
    [1_500, '1.5K'],
    [2_500_000, '2.5M'],
  ])('formats %i monthly calls as %s', (callsThisMonth, expected) => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth }} />);

    expect(screen.getByText('Calls this month')).toBeInTheDocument();
    expect(screen.getByText(expected)).toBeInTheDocument();
  });

  it('shows the daily call count, formatted success rate, and error count', () => {
    renderWithProviders(
      <UsageStats
        stats={{ callsThisMonth: 1_500, callsToday: 12, successRate: 98, errorCount: 30 }}
      />
    );

    expect(screen.getByText('12 today')).toBeInTheDocument();
    expect(screen.getByText('Success rate')).toBeInTheDocument();
    expect(screen.getByText('98.0%')).toBeInTheDocument();
    expect(screen.getByText('30 errors')).toBeInTheDocument();
  });

  it.each([
    [250, '250ms'],
    [1_500, '1.50s'],
  ])('formats %i milliseconds of average latency as %s', (avgLatencyMs, expected) => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth: 1, avgLatencyMs }} />);

    expect(screen.getByText('Avg. latency')).toBeInTheDocument();
    expect(screen.getByText(expected)).toBeInTheDocument();
  });

  it('shows a dash when the last call timestamp is missing', () => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth: 1 }} />);

    expect(screen.getByText('Last called')).toBeInTheDocument();
    expect(screen.getByText('—')).toBeInTheDocument();
  });

  it('shows the last call as a relative time', () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-15T12:00:00Z'));

    renderWithProviders(
      <UsageStats stats={{ callsThisMonth: 1, lastCalledAt: '2026-01-15T11:55:00Z' }} />
    );

    expect(screen.getByText('5m ago')).toBeInTheDocument();
  });

  it.each([
    { trend: 'up', label: 'Increasing' },
    { trend: 'down', label: 'Decreasing' },
    { trend: 'stable', label: 'Stable' },
  ] as const)('shows $label for a $trend trend', ({ trend, label }) => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth: 1, trend }} />);

    expect(screen.getByText(label)).toBeInTheDocument();
  });
});
