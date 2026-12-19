// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { StatusMix } from '@/pages/CallFlow/components/StatusMix';
import { renderWithProviders } from '@/test/helpers';

it('shows the empty state when a status count is negative despite a positive total', () => {
  renderWithProviders(
    <StatusMix
      entries={[
        { statusClass: '2xx', label: '2xx Success', count: 10 },
        { statusClass: '5xx', label: '5xx Failures', count: -2 },
      ]}
    />
  );

  expect(screen.getByText('No status mix data in this period')).toBeInTheDocument();
  expect(screen.queryByTestId('status-mix-chart')).not.toBeInTheDocument();
});
