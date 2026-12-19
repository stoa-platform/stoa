// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { LiveTraces, type TraceEntry } from '../../pages/CallFlow/components/LiveTraces';
import { renderWithProviders } from '../../test/helpers';

describe('regression/live-traces-pagination', () => {
  it('navigates between traces and disables the button at each page boundary', async () => {
    const user = userEvent.setup();
    const traces: TraceEntry[] = ['orders', 'products'].map((id) => ({
      id,
      route: `/api/${id}`,
      method: 'GET',
      mode: 'edge-mcp',
      statusCode: 200,
      durationMs: 45,
      timestamp: '2026-03-17T12:00:00Z',
      spans: [],
    }));

    renderWithProviders(<LiveTraces traces={traces} pageSize={1} />);

    const previous = screen.getByRole('button', { name: 'Previous page' });
    const next = screen.getByRole('button', { name: 'Next page' });
    expect(previous).toBeDisabled();
    expect(next).toBeEnabled();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.queryByText('GET /api/products')).not.toBeInTheDocument();

    await user.click(next);
    expect(previous).toBeEnabled();
    expect(next).toBeDisabled();
    expect(screen.getByText('GET /api/products')).toBeVisible();
    expect(screen.queryByText('GET /api/orders')).not.toBeInTheDocument();

    await user.click(previous);
    expect(previous).toBeDisabled();
    expect(next).toBeEnabled();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.queryByText('GET /api/products')).not.toBeInTheDocument();
  });
});
