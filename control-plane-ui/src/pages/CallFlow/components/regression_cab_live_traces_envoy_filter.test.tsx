// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { LiveTraces, type TraceEntry } from './LiveTraces';

function makeTrace(id: string, route: string, mode: string): TraceEntry {
  return {
    id,
    route,
    method: 'GET',
    mode,
    statusCode: 200,
    durationMs: 42,
    timestamp: '2026-03-17T12:00:00Z',
    spans: [],
  };
}

const mixedTraces: TraceEntry[] = [
  makeTrace('gw-1', '/api/customers', 'edge-mcp'),
  makeTrace('sidecar-1', '/api/billing', 'sidecar'),
  makeTrace('envoy-1', '/api/orders', 'envoy'),
  makeTrace('connect-1', '/api/inventory', 'connect'),
  makeTrace('envoy-2', '/api/payments', 'envoy'),
];

describe('regression/CAB-3296 LiveTraces Envoy-only toggle filter', () => {
  it('renders the Envoy uniquement toggle disabled by default with the full unfiltered list', () => {
    render(<LiveTraces traces={mixedTraces} pageSize={10} />);

    const toggle = screen.getByRole('button', { name: 'Envoy uniquement' });
    expect(toggle).toBeVisible();
    expect(toggle).toHaveAttribute('aria-pressed', 'false');

    expect(screen.getByText('GET /api/customers')).toBeVisible();
    expect(screen.getByText('GET /api/billing')).toBeVisible();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.getByText('GET /api/inventory')).toBeVisible();
    expect(screen.getByText('GET /api/payments')).toBeVisible();
  });

  it('filters to Envoy traces only when activated and resets pagination to page 1', async () => {
    const user = userEvent.setup();
    render(<LiveTraces traces={mixedTraces} pageSize={2} />);

    const toggle = screen.getByRole('button', { name: 'Envoy uniquement' });
    const previous = screen.getByRole('button', { name: 'Previous page' });
    const next = screen.getByRole('button', { name: 'Next page' });

    // Start on page 1, navigate to page 2
    expect(previous).toBeDisabled();
    expect(screen.getByText('1–2 of 5')).toBeVisible();
    await user.click(next);
    expect(previous).toBeEnabled();
    expect(screen.getByText('3–4 of 5')).toBeVisible();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.getByText('GET /api/inventory')).toBeVisible();

    // Activate Envoy-only filter: resets to page 1 and displays only Envoy traces
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.getByText('GET /api/payments')).toBeVisible();
    expect(screen.queryByText('GET /api/customers')).not.toBeInTheDocument();
    expect(screen.queryByText('GET /api/billing')).not.toBeInTheDocument();
    expect(screen.queryByText('GET /api/inventory')).not.toBeInTheDocument();
    // Only 2 Envoy traces with pageSize 2 -> single page (no pagination footer)
    expect(screen.queryByRole('button', { name: 'Previous page' })).not.toBeInTheDocument();
  });

  it('resets to page 1 when multiple pages of Envoy traces remain after activation', async () => {
    const user = userEvent.setup();
    render(<LiveTraces traces={mixedTraces} pageSize={1} />);

    const toggle = screen.getByRole('button', { name: 'Envoy uniquement' });
    const next = screen.getByRole('button', { name: 'Next page' });
    const previous = screen.getByRole('button', { name: 'Previous page' });

    // Advance to page 2
    await user.click(next);
    expect(previous).toBeEnabled();
    expect(screen.getByText('2–2 of 5')).toBeVisible();
    expect(screen.getByText('GET /api/billing')).toBeVisible();

    // Activate Envoy-only filter -> resets to page 1 of Envoy results (1–1 of 2)
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(previous).toBeDisabled();
    expect(next).toBeEnabled();
    expect(screen.getByText('1–1 of 2')).toBeVisible();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.queryByText('GET /api/payments')).not.toBeInTheDocument();

    // Page 2 shows the second Envoy trace
    await user.click(next);
    expect(screen.getByText('2–2 of 2')).toBeVisible();
    expect(screen.getByText('GET /api/payments')).toBeVisible();
    expect(next).toBeDisabled();
  });

  it('displays the existing empty state when no Envoy traces exist and keeps the toggle interactive', async () => {
    const user = userEvent.setup();
    const nonEnvoyTraces: TraceEntry[] = [
      makeTrace('gw-1', '/api/customers', 'edge-mcp'),
      makeTrace('sidecar-1', '/api/billing', 'sidecar'),
    ];
    render(<LiveTraces traces={nonEnvoyTraces} pageSize={1} />);

    const toggle = screen.getByRole('button', { name: 'Envoy uniquement' });
    await user.click(toggle);

    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByRole('status')).toHaveTextContent('No matching traces');
    expect(screen.queryByText('GET /api/customers')).not.toBeInTheDocument();
    expect(screen.queryByText('GET /api/billing')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Next page' })).not.toBeInTheDocument();

    // Deactivating recovers the unfiltered traces
    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(screen.queryByRole('status')).not.toBeInTheDocument();
    expect(screen.getByText('GET /api/customers')).toBeVisible();
    expect(screen.getByText('1–1 of 2')).toBeVisible();
  });

  it('restores all traces identically when deactivated after being enabled', async () => {
    const user = userEvent.setup();
    render(<LiveTraces traces={mixedTraces} pageSize={10} />);

    const toggle = screen.getByRole('button', { name: 'Envoy uniquement' });

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.queryByText('GET /api/customers')).not.toBeInTheDocument();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.getByText('GET /api/payments')).toBeVisible();

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByText('GET /api/customers')).toBeVisible();
    expect(screen.getByText('GET /api/billing')).toBeVisible();
    expect(screen.getByText('GET /api/orders')).toBeVisible();
    expect(screen.getByText('GET /api/inventory')).toBeVisible();
    expect(screen.getByText('GET /api/payments')).toBeVisible();
  });
});
