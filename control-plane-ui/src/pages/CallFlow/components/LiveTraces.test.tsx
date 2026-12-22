import { describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import { LiveTraces } from './LiveTraces';
import type { TraceEntry } from './LiveTraces';

const mockTrace: TraceEntry = {
  id: 'trace-001',
  route: '/api/customers',
  method: 'GET',
  mode: 'edge-mcp',
  statusCode: 200,
  durationMs: 45,
  timestamp: '2026-03-17T12:00:00Z',
  spans: [
    {
      name: 'gateway_ingress',
      service: 'stoa-gateway',
      startOffsetMs: 0,
      durationMs: 5,
      status: 'success',
    },
    {
      name: 'auth_validation',
      service: 'stoa-gateway',
      startOffsetMs: 5,
      durationMs: 10,
      status: 'success',
    },
    {
      name: 'backend_call',
      service: 'stoa-gateway',
      startOffsetMs: 15,
      durationMs: 25,
      status: 'success',
    },
  ],
};

const errorTrace: TraceEntry = {
  ...mockTrace,
  id: 'trace-002',
  statusCode: 500,
  durationMs: 1200,
  spans: [
    {
      name: 'gateway_ingress',
      service: 'stoa-gateway',
      startOffsetMs: 0,
      durationMs: 5,
      status: 'success',
    },
    {
      name: 'backend_call',
      service: 'stoa-gateway',
      startOffsetMs: 5,
      durationMs: 1195,
      status: 'error',
    },
  ],
};

const envoyTrace: TraceEntry = { ...mockTrace, id: 'trace-ABC', route: '/orders', mode: 'envoy' };

describe('LiveTraces', () => {
  it('renders empty state when no traces', () => {
    const { rerender } = render(<LiveTraces traces={[]} />);
    expect(screen.getByText(/no recent traces/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Exporter CSV' })).toBeDisabled();
    rerender(<LiveTraces traces={[]} emptyMessage="Waiting for traffic" />);
    expect(screen.getByText('Waiting for traffic')).toBeVisible();
    expect(screen.getByTestId('live-traces-export-csv')).toBeDisabled();
  });

  it('renders trace table with data', () => {
    render(<LiveTraces traces={[mockTrace]} />);
    expect(screen.getByText(/GET \/api\/customers/)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: 'View trace GET /api/customers' })
    ).toHaveAccessibleName('View trace GET /api/customers');
    expect(screen.getByText('45ms')).toBeInTheDocument();
    expect(screen.getByText('200')).toBeInTheDocument();
    expect(screen.getByRole('cell', { name: 'Gateway' })).toBeVisible();
  });

  it('finds an Envoy trace by part of its ID regardless of case', () => {
    render(<LiveTraces traces={[mockTrace, envoyTrace]} />);
    fireEvent.change(screen.getByRole('searchbox', { name: /trace id or route/i }), {
      target: { value: 'Ab' },
    });

    expect(screen.getByRole('cell', { name: 'Envoy' })).toBeVisible();
    expect(screen.queryByText('GET /api/customers')).not.toBeInTheDocument();
  });

  it('filters by mode and restores all traces when Tous is selected', () => {
    render(<LiveTraces traces={[mockTrace, envoyTrace]} />);
    const mode = screen.getByRole('combobox', { name: /mode/i });
    expect(screen.getByRole('option', { name: 'Tous' })).toHaveValue('');
    fireEvent.change(mode, { target: { value: 'envoy' } });
    expect(screen.getByText('GET /orders')).toBeVisible();
    expect(screen.queryByText('GET /api/customers')).not.toBeInTheDocument();

    fireEvent.change(mode, { target: { value: '' } });
    expect(screen.getByText('GET /api/customers')).toBeVisible();
    expect(screen.getByText('GET /orders')).toBeVisible();
  });

  it('toggles the Envoy uniquement button to filter Envoy traces and restore all traces', () => {
    render(<LiveTraces traces={[mockTrace, envoyTrace]} />);
    const toggle = screen.getByRole('button', { name: 'Envoy uniquement' });
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByText('GET /api/customers')).toBeVisible();
    expect(screen.getByText('GET /orders')).toBeVisible();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(screen.getByText('GET /orders')).toBeVisible();
    expect(screen.queryByText('GET /api/customers')).not.toBeInTheDocument();

    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByText('GET /api/customers')).toBeVisible();
    expect(screen.getByText('GET /orders')).toBeVisible();
  });

  it('keeps the filters available when no traces match', () => {
    render(<LiveTraces traces={[mockTrace]} />);
    const search = screen.getByRole('searchbox');
    const exportButton = screen.getByRole('button', { name: 'Exporter CSV' });
    expect(exportButton).toHaveAttribute('type', 'button');
    expect(exportButton).toBeEnabled();
    fireEvent.change(search, { target: { value: 'unmatched' } });
    expect(screen.getByRole('status')).toHaveTextContent('No matching traces');
    expect(exportButton).toBeDisabled();
    fireEvent.change(search, { target: { value: '' } });
    expect(exportButton).toBeEnabled();
    expect(screen.getByText('GET /api/customers')).toBeVisible();
  });

  it('highlights 5xx server errors with red background', () => {
    const { container } = render(<LiveTraces traces={[errorTrace]} />);
    const row = container.querySelector('tr.bg-red-50\\/50');
    expect(row).toBeInTheDocument();
  });

  it('highlights 4xx client errors with yellow (not red)', () => {
    const clientErrorTrace: TraceEntry = { ...mockTrace, id: 'trace-003', statusCode: 404 };
    const { container } = render(<LiveTraces traces={[clientErrorTrace]} />);
    expect(container.querySelector('tr.bg-yellow-50\\/40')).toBeInTheDocument();
    expect(container.querySelector('tr.bg-red-50\\/50')).not.toBeInTheDocument();
  });

  it('calls onSelectTrace on row click', () => {
    const handler = vi.fn();
    render(<LiveTraces traces={[mockTrace]} onSelectTrace={handler} />);
    fireEvent.click(screen.getByText('45ms').closest('tr')!);
    expect(handler).toHaveBeenCalledWith('trace-001');
  });

  it('renders span legend', () => {
    render(<LiveTraces traces={[mockTrace]} />);
    expect(screen.getByText('gateway ingress')).toBeInTheDocument();
    expect(screen.getByText('auth validation')).toBeInTheDocument();
    expect(screen.getByText('backend call')).toBeInTheDocument();
  });
});
