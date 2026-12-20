import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import type { ToolUsageStat } from '../../types';
import { TopTools } from './TopTools';

const tools: ToolUsageStat[] = [
  {
    tool_id: 'tool-1',
    tool_name: 'list-apis',
    call_count: 25,
    success_rate: 92.36,
    avg_latency_ms: 240,
  },
  {
    tool_id: 'tool-2',
    tool_name: 'get-api',
    call_count: 100,
    success_rate: 100,
    avg_latency_ms: 1250,
  },
];

describe('TopTools', () => {
  it('renders the loading skeleton and title when isLoading is true', () => {
    const { container } = renderWithProviders(<TopTools tools={[]} isLoading />);

    expect(container.querySelector('.animate-pulse')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Top Tools' })).toBeInTheDocument();
  });

  it('renders an empty state when no tools were used', () => {
    renderWithProviders(<TopTools tools={[]} />);

    expect(screen.getByText('No tools used yet')).toBeInTheDocument();
  });

  it('renders tools in the given order with their ranks and call counts', () => {
    const { container } = renderWithProviders(<TopTools tools={tools} />);
    const rows = container.querySelectorAll<HTMLElement>('.group');

    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText('1.')).toBeInTheDocument();
    expect(within(rows[0]).getByText('list-apis')).toBeInTheDocument();
    expect(within(rows[0]).getByText('25')).toBeInTheDocument();
    expect(within(rows[1]).getByText('2.')).toBeInTheDocument();
    expect(within(rows[1]).getByText('get-api')).toBeInTheDocument();
    expect(within(rows[1]).getByText('100')).toBeInTheDocument();
  });

  it('scales each bar to the highest call count', () => {
    const { container } = renderWithProviders(<TopTools tools={tools} />);
    const rows = container.querySelectorAll('.group');

    expect(rows[0].querySelector('[style*="width"]')).toHaveStyle({ width: '25%' });
    expect(rows[1].querySelector('[style*="width"]')).toHaveStyle({ width: '100%' });
  });

  it('renders success rates to one decimal place and formats latency', () => {
    renderWithProviders(<TopTools tools={tools} />);

    expect(screen.getByText('92.4% success')).toBeInTheDocument();
    expect(screen.getByText('240ms avg')).toBeInTheDocument();
    expect(screen.getByText('100.0% success')).toBeInTheDocument();
    expect(screen.getByText('1.25s avg')).toBeInTheDocument();
  });
});
