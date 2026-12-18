import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CallsTable } from '../../components/usage/CallsTable';
import { renderWithProviders } from '../../test/helpers';
import type { UsageCall } from '../../types';

describe('regression/calls-table-pagination', () => {
  it('returns to page 1 when a refresh leaves only one call', () => {
    const calls: UsageCall[] = Array.from({ length: 26 }, (_, index) => ({
      id: `call-${index}`,
      timestamp: '2026-02-22T12:00:00Z',
      tool_id: `tool-${index}`,
      tool_name: `Tool ${index}`,
      status: 'success',
      latency_ms: 120,
    }));
    const { rerender } = renderWithProviders(<CallsTable calls={calls} />);

    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText(/Page 2\/2/)).toBeVisible();
    expect(screen.getByText('Tool 25')).toBeVisible();

    rerender(<CallsTable calls={calls.slice(0, 1)} />);

    expect(screen.getByText(/Page 1\/1/)).toBeVisible();
    expect(screen.getByText('Tool 0')).toBeVisible();
  });
});
