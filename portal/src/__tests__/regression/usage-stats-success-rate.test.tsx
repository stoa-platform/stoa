// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { UsageStats } from '../../components/tools/UsageStats';
import { renderWithProviders } from '../../test/helpers';

describe('regression/usage-stats-success-rate', () => {
  it.each([
    { successRate: 0, expected: '0.0%' },
    { successRate: 98.5, expected: '98.5%' },
    { successRate: undefined, expected: '-' },
  ])('renders $expected for a success rate of $successRate', ({ successRate, expected }) => {
    renderWithProviders(
      <UsageStats stats={{ callsThisMonth: 10, avgLatencyMs: 120, successRate }} />
    );

    expect(screen.getByText(expected)).toBeInTheDocument();
  });
});
