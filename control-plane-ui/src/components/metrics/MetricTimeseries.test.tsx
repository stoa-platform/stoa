// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import { usePrometheusRange } from '../../hooks/usePrometheus';
import { renderWithProviders } from '../../test/helpers';
import { MetricTimeseries } from './MetricTimeseries';

vi.mock('../../hooks/usePrometheus', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../hooks/usePrometheus')>()),
  usePrometheusRange: vi.fn(),
}));

// The real SparklineChart renders an aria-hidden SVG without an accessible role,
// so it is replaced by a stub exposing a test id and the received point count.
vi.mock('../charts/SparklineChart', () => ({
  SparklineChart: ({ data }: { data: unknown[] }) => (
    <div data-testid="sparkline-chart" data-points={data.length} />
  ),
}));

const props = { label: 'Gateway latency', query: 'histogram_quantile(0.95, latency_bucket)' };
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
  { timestamp: 300, value: 15 },
];

describe('MetricTimeseries', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(usePrometheusRange).mockReturnValue(rangeResult);
  });

  it('renders the label as a heading', () => {
    renderWithProviders(<MetricTimeseries {...props} />);

    expect(screen.getByRole('heading', { name: 'Gateway latency' })).toBeVisible();
  });

  it('shows an empty placeholder while the range query loads', () => {
    vi.mocked(usePrometheusRange).mockReturnValue({
      ...rangeResult,
      data: rangePoints,
      loading: true,
    });

    renderWithProviders(<MetricTimeseries {...props} />);

    const placeholder = screen.getByRole('heading', { name: 'Gateway latency' }).nextElementSibling;
    expect(placeholder).toBeInTheDocument();
    expect(placeholder).toBeEmptyDOMElement();
    expect(screen.queryByTestId('sparkline-chart')).not.toBeInTheDocument();
    expect(screen.queryByText('No data')).not.toBeInTheDocument();
    expect(screen.queryByText('Metrics unavailable')).not.toBeInTheDocument();
  });

  it('shows Metrics unavailable when the range query fails', () => {
    vi.mocked(usePrometheusRange).mockReturnValue({
      ...rangeResult,
      error: 'Prometheus unavailable',
    });

    renderWithProviders(<MetricTimeseries {...props} />);

    expect(screen.getByText('Metrics unavailable')).toBeVisible();
    expect(screen.queryByTestId('sparkline-chart')).not.toBeInTheDocument();
    expect(screen.queryByText('No data')).not.toBeInTheDocument();
  });

  it.each([
    { description: 'missing range data', data: null },
    { description: 'zero points', data: [] },
    { description: 'one point', data: rangePoints.slice(0, 1) },
  ])('shows No data with $description', ({ data }) => {
    vi.mocked(usePrometheusRange).mockReturnValue({ ...rangeResult, data });

    renderWithProviders(<MetricTimeseries {...props} />);

    expect(screen.getByText('No data')).toBeVisible();
    expect(screen.queryByTestId('sparkline-chart')).not.toBeInTheDocument();
  });

  it.each([2, 3])('renders the sparkline with %i points', (count) => {
    vi.mocked(usePrometheusRange).mockReturnValue({
      ...rangeResult,
      data: rangePoints.slice(0, count),
    });

    renderWithProviders(<MetricTimeseries {...props} />);

    expect(screen.getByTestId('sparkline-chart')).toHaveAttribute('data-points', String(count));
    expect(screen.queryByText('No data')).not.toBeInTheDocument();
    expect(screen.queryByText('Metrics unavailable')).not.toBeInTheDocument();
  });

  it('calls the range hook with the query and default duration and step', () => {
    renderWithProviders(<MetricTimeseries {...props} />);

    expect(usePrometheusRange).toHaveBeenCalledWith(props.query, 3600, '1m');
  });

  it('forwards a custom duration and step to the range hook', () => {
    renderWithProviders(<MetricTimeseries {...props} duration={900} step="15s" />);

    expect(usePrometheusRange).toHaveBeenCalledWith(props.query, 900, '15s');
  });
});
