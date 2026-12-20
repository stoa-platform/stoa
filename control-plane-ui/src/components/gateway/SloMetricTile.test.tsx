// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import { usePrometheusQuery } from '../../hooks/usePrometheus';
import { renderWithProviders } from '../../test/helpers';
import { SloMetricTile } from './SloMetricTile';

vi.mock('../../hooks/usePrometheus', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../hooks/usePrometheus')>()),
  usePrometheusQuery: vi.fn(),
}));

const props = {
  label: 'Availability',
  query: 'gateway_availability_percent',
  unit: '%',
  testId: 'gateway-availability',
};
const instantResult: ReturnType<typeof usePrometheusQuery> = {
  data: [{ metric: {}, value: [100, '99.876'] }],
  loading: false,
  error: null,
  refetch: vi.fn(),
};

describe('SloMetricTile', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(usePrometheusQuery).mockReturnValue(instantResult);
  });

  it('renders the label and the value with two decimal places followed by the unit', () => {
    renderWithProviders(<SloMetricTile {...props} />);

    const tile = within(screen.getByTestId(props.testId));
    const value = tile.getByText('99.88');
    expect(tile.getByText('Availability')).toBeVisible();
    expect(value).toBeVisible();
    expect(value).toHaveTextContent(/^99\.88%$/);
    expect(usePrometheusQuery).toHaveBeenCalledWith(props.query);
  });

  it('uses the supplied number of decimal places', () => {
    renderWithProviders(<SloMetricTile {...props} digits={1} />);

    const value = within(screen.getByTestId(props.testId)).getByText('99.9');
    expect(value).toHaveTextContent(/^99\.9%$/);
  });

  it('shows a loading placeholder while the query loads', () => {
    vi.mocked(usePrometheusQuery).mockReturnValue({ ...instantResult, loading: true });

    renderWithProviders(<SloMetricTile {...props} />);

    const tile = within(screen.getByTestId(props.testId));
    expect(tile.getByText('Availability').nextElementSibling).toBeEmptyDOMElement();
    expect(tile.queryByText('99.88')).not.toBeInTheDocument();
  });

  it('shows Unavailable with the query error as its title', () => {
    const error = 'Prometheus unavailable';
    vi.mocked(usePrometheusQuery).mockReturnValue({ ...instantResult, data: null, error });

    renderWithProviders(<SloMetricTile {...props} />);

    const unavailable = within(screen.getByTestId(props.testId)).getByText('Unavailable');
    expect(unavailable).toBeVisible();
    expect(unavailable).toHaveAttribute('title', error);
  });

  it('shows a dash when the query returns no value', () => {
    vi.mocked(usePrometheusQuery).mockReturnValue({ ...instantResult, data: null });

    renderWithProviders(<SloMetricTile {...props} />);

    expect(within(screen.getByTestId(props.testId)).getByText('—')).toBeVisible();
  });
});
