import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { ErrorTaxonomyChart } from './ErrorTaxonomyChart';

describe('ErrorTaxonomyChart', () => {
  it('only shows the empty message when there are no categories', () => {
    const { container } = render(<ErrorTaxonomyChart items={[]} totalErrors={0} />);

    expect(screen.getByText('No error data available')).toBeVisible();
    expect(container).toHaveTextContent(/^No error data available$/);
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
  });

  it('renders labels, counts, percentages, and proportional bars for each category', () => {
    const categories = [
      { category: 'auth', label: 'Auth', count: 8, percentage: 20, width: '50%', fill: '#ef4444' },
      {
        category: 'rate_limit',
        label: 'Rate Limit',
        count: 4,
        percentage: 10,
        width: '25%',
        fill: '#f59e0b',
      },
      {
        category: 'backend',
        label: 'Backend',
        count: 16,
        percentage: 40,
        width: '100%',
        fill: '#f97316',
      },
      {
        category: 'timeout',
        label: 'Timeout',
        count: 2,
        percentage: 5,
        width: '12.5%',
        fill: '#8b5cf6',
      },
      {
        category: 'validation',
        label: 'Validation',
        count: 1,
        percentage: 2.5,
        width: '6.25%',
        fill: '#3b82f6',
      },
      {
        category: 'unexpected_error',
        label: 'unexpected_error',
        count: 6,
        percentage: 15,
        width: '37.5%',
        fill: '#6b7280',
      },
    ];
    const items = categories.map(({ category, count, percentage }) => ({
      category,
      count,
      avg_duration_ms: null,
      percentage,
    }));

    render(<ErrorTaxonomyChart items={items} totalErrors={40} />);

    expect(screen.getAllByRole('img')).toHaveLength(6);
    for (const { label, count, percentage, width, fill } of categories) {
      expect(screen.getByText(label)).toBeVisible();
      expect(screen.getByText(String(count))).toBeVisible();
      expect(screen.getByText(`${percentage}%`)).toBeVisible();

      const chart = screen.getByRole('img', { name: `${label}: ${count}` });
      const bar = chart.querySelector('rect:last-of-type');
      expect(bar).toHaveAttribute('width', width);
      expect(bar).toHaveAttribute('fill', fill);
    }
    expect(screen.getByText('40 total errors across 6 categories')).toBeVisible();
  });

  it('renders zero-width bars when every count is zero', () => {
    const items = [
      { category: 'auth', count: 0, avg_duration_ms: null, percentage: 0 },
      { category: 'timeout', count: 0, avg_duration_ms: null, percentage: 0 },
    ];

    render(<ErrorTaxonomyChart items={items} totalErrors={0} />);

    for (const name of ['Auth: 0', 'Timeout: 0']) {
      const chart = screen.getByRole('img', { name });
      expect(chart.querySelector('rect:last-of-type')).toHaveAttribute('width', '0%');
    }
  });
});
