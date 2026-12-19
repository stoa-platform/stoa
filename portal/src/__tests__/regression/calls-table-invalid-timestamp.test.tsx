// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CallsTable } from '../../components/usage/CallsTable';
import { renderWithProviders } from '../../test/helpers';
import type { UsageCall } from '../../types';

describe('regression/calls-table-invalid-timestamp', () => {
  it.each(['', 'not-a-date'])('shows a dash in the time cell for %j', (timestamp) => {
    const call: UsageCall = {
      id: 'call-1',
      timestamp,
      tool_id: 'tool-1',
      tool_name: 'list-apis',
      status: 'success',
      latency_ms: 120,
    };

    renderWithProviders(<CallsTable calls={[call]} />);

    expect(screen.getAllByRole('cell')[0]).toHaveTextContent(/^—$/);
    expect(screen.queryByText('Invalid Date')).not.toBeInTheDocument();
  });
});
