// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { LiveTraces, type TraceEntry } from '../../pages/CallFlow/components/LiveTraces';
import { renderWithProviders } from '../../test/helpers';

const traces: TraceEntry[] = [
  { id: 'a1', route: '/Orders', mode: 'edge-mcp' },
  { id: 'b2', route: '/ORDERS/42', mode: 'envoy' },
  { id: 'trace-Orders-3', route: '/customers', mode: 'envoy' },
  { id: 'd4', route: '/products', mode: 'envoy' },
].map((trace) => ({
  ...trace,
  method: 'GET',
  statusCode: 200,
  durationMs: 45,
  timestamp: '2026-03-17T12:00:00Z',
  spans: [],
}));

describe('regression/CAB-1977', () => {
  it('combines case-insensitive ID or route matches with the Envoy mode before paging', async () => {
    const user = userEvent.setup();
    renderWithProviders(<LiveTraces traces={traces} pageSize={1} />);
    const next = screen.getByRole('button', { name: 'Next page' });
    const previous = screen.getByRole('button', { name: 'Previous page' });

    await user.click(next);
    expect(previous).toBeEnabled();
    await user.type(screen.getByRole('searchbox', { name: /trace id or route/i }), 'oRdErS');
    expect(previous).toBeDisabled();
    expect(screen.getByText('1–1 of 3')).toBeVisible();
    expect(screen.getByText('GET /Orders')).toBeVisible();

    await user.click(next);
    expect(previous).toBeEnabled();
    await user.selectOptions(screen.getByRole('combobox', { name: /mode/i }), 'envoy');
    expect(previous).toBeDisabled();
    expect(screen.getByText('1–1 of 2')).toBeVisible();
    expect(screen.getByText('GET /ORDERS/42')).toBeVisible();

    await user.click(next);
    expect(screen.getByText('GET /customers')).toBeVisible();
    expect(next).toBeDisabled();
  });
});
