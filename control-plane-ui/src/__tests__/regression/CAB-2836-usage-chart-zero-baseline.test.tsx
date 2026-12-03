// regression for CAB-2836: UsageChart trend must stay at 0.0% when the
// previous three-point window averages to zero (no division by zero).
import { describe, it, expect, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { UsageChart } from '../../components/tools/UsageChart';

// JSDOM has no layout engine, so stub Recharts with plain elements.
vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => (
    <div data-testid="responsive-container">{children}</div>
  ),
  BarChart: ({ children }: { children: React.ReactNode }) => (
    <svg data-testid="bar-chart">{children}</svg>
  ),
  Bar: () => <rect data-testid="bar" />,
  XAxis: () => <g data-testid="x-axis" />,
  YAxis: () => <g data-testid="y-axis" />,
  CartesianGrid: () => <g data-testid="grid" />,
  Tooltip: () => <g data-testid="tooltip" />,
}));

describe('regression/CAB-2836 UsageChart zero-baseline trend', () => {
  it('shows 0.0% for call counts [0, 0, 0, 5, 5, 5]', () => {
    const data = [0, 0, 0, 5, 5, 5].map((calls, i) => ({
      timestamp: `2026-02-1${i}`,
      calls,
      successRate: 1,
      avgLatencyMs: 10,
      costUnits: 0,
    }));
    render(<UsageChart data={data} metric="calls" title="API Calls" />);
    expect(screen.getByText('0.0%')).toBeInTheDocument();
    expect(screen.queryByText(/Infinity|NaN/)).not.toBeInTheDocument();
  });
});
