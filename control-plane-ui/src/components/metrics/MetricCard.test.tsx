// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import { usePrometheusQuery, usePrometheusRange } from '../../hooks/usePrometheus';
import { renderWithProviders } from '../../test/helpers';
import { MetricCard } from './MetricCard';

vi.mock('../../hooks/usePrometheus', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../hooks/usePrometheus')>()),
  usePrometheusQuery: vi.fn(),
  usePrometheusRange: vi.fn(),
}));

const props = { label: 'Request rate', query: 'rate(requests_total[5m])' };
const instantResult: ReturnType<typeof usePrometheusQuery> = {
  data: [{ metric: {}, value: [100, '12.36'] }],
  loading: false,
  error: null,
  refetch: vi.fn(),
};
const rangeResult: ReturnType<typeof usePrometheusRange> = {
  data: null,
  series: null,
  loading: false,
  error: null,
  refetch: vi.fn(),
};
const rangePoints = [
  { timestamp: 100, value: 10 },
  { timestamp: 200, value: 20 },
];

describe('MetricCard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(usePrometheusQuery).mockReturnValue(instantResult);
    vi.mocked(usePrometheusRange).mockReturnValue(rangeResult);
  });

  it('renders the label and the supplied icon', () => {
    const Icon = () => <span role="img" aria-label="Request rate icon" />;
    renderWithProviders(<MetricCard {...props} icon={Icon} />);

    expect(screen.getByText('Request rate')).toBeVisible();
    expect(screen.getByRole('img', { name: 'Request rate icon' })).toBeVisible();
  });

  it.each(['instant', 'range'])('shows a loading placeholder while the %s query loads', (query) => {
    vi.mocked(usePrometheusQuery).mockReturnValue({
      ...instantResult,
      loading: query === 'instant',
    });
    vi.mocked(usePrometheusRange).mockReturnValue({ ...rangeResult, loading: query === 'range' });

    renderWithProviders(<MetricCard {...props} />);

    expect(screen.getByText('Request rate').nextElementSibling).toBeEmptyDOMElement();
    expect(screen.queryByText('12.4')).not.toBeInTheDocument();
  });

  it('shows Unavailable when the instant query fails', () => {
    vi.mocked(usePrometheusQuery).mockReturnValue({
      ...instantResult,
      data: null,
      error: 'Prometheus unavailable',
    });

    renderWithProviders(<MetricCard {...props} />);

    expect(screen.getByText('Unavailable')).toBeVisible();
  });

  it('shows a dash when the instant query returns no value', () => {
    vi.mocked(usePrometheusQuery).mockReturnValue({ ...instantResult, data: [] });

    renderWithProviders(<MetricCard {...props} />);

    expect(screen.getByText('—')).toBeVisible();
  });

  it('rounds the value to one decimal by default and renders without an icon', () => {
    renderWithProviders(<MetricCard {...props} />);

    expect(screen.getByText('12.4')).toBeVisible();
    expect(screen.queryByRole('img')).not.toBeInTheDocument();
  });

  it('passes the parsed value to the custom formatter', () => {
    const format = vi.fn((value: number | null) => `${value} req/s`);

    renderWithProviders(<MetricCard {...props} format={format} />);

    expect(format).toHaveBeenCalledWith(12.36);
    expect(screen.getByText('12.36 req/s')).toBeVisible();
  });

  it('falls back to the instant query and default range options', () => {
    renderWithProviders(<MetricCard {...props} />);

    expect(usePrometheusQuery).toHaveBeenCalledWith(props.query);
    expect(usePrometheusRange).toHaveBeenCalledWith(props.query, 3600, '5m');
  });

  it('uses the supplied range query, duration, and step', () => {
    const rangeQuery = 'rate(requests_total[1m])';

    renderWithProviders(
      <MetricCard {...props} rangeQuery={rangeQuery} rangeDuration={1800} rangeStep="1m" />
    );

    expect(usePrometheusRange).toHaveBeenCalledWith(rangeQuery, 1800, '1m');
  });

  it.each([
    { description: 'missing range data', data: null },
    { description: 'zero points', data: [] },
    { description: 'one point', data: rangePoints.slice(0, 1) },
  ])('omits the sparkline with $description', ({ data }) => {
    vi.mocked(usePrometheusRange).mockReturnValue({ ...rangeResult, data });

    const { container } = renderWithProviders(<MetricCard {...props} />);

    expect(container.querySelector('svg')).not.toBeInTheDocument();
    expect(screen.queryByText('No data')).not.toBeInTheDocument();
  });

  it('renders the sparkline as soon as the range has two points', () => {
    vi.mocked(usePrometheusRange).mockReturnValue({ ...rangeResult, data: rangePoints });

    const { container } = renderWithProviders(<MetricCard {...props} />);

    expect(container.querySelector('svg polyline')).toBeInTheDocument();
  });
});
