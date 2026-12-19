// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { StatusMix } from '@/pages/CallFlow/components/StatusMix';
import { renderWithProviders } from '@/test/helpers';

describe('StatusMix', () => {
  it.each([NaN, Infinity])('renders the empty state when the total is %s', (count) => {
    renderWithProviders(
      <StatusMix
        entries={[
          { statusClass: '2xx', label: '2xx Success', count: 10 },
          { statusClass: '5xx', label: '5xx Failures', count },
        ]}
      />
    );

    expect(screen.getByText('No status mix data in this period')).toBeInTheDocument();
    expect(screen.queryByTestId('status-mix-chart')).not.toBeInTheDocument();
  });
});
