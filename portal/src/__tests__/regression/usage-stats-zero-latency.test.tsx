// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { UsageStats } from '../../components/tools/UsageStats';
import { renderWithProviders } from '../../test/helpers';

describe('regression/usage-stats-zero-latency', () => {
  it.each([
    [0, '0ms'],
    [250, '250ms'],
    [1500, '1.50s'],
    [undefined, '-'],
  ])('renders average latency %s as %s', (avgLatencyMs, expected) => {
    const stats = { callsThisMonth: 1, successRate: 100, avgLatencyMs };
    renderWithProviders(<UsageStats stats={stats} />);
    expect(screen.getByText(expected)).toBeInTheDocument();
  });
});
