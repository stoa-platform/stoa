import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../../test/helpers';
import { ThroughputChart } from './ThroughputChart';

const emptyMessage = 'No throughput data for 1h';
const proxyMode = { label: 'Proxy', color: '#10B981' };

describe('ThroughputChart', () => {
  it.each([
    { scenario: 'no series', series: [] },
    { scenario: 'null data', series: [{ ...proxyMode, data: null }] },
    { scenario: 'an empty data array', series: [{ ...proxyMode, data: [] }] },
  ])('shows the range-specific empty message with $scenario', ({ series }) => {
    renderWithProviders(<ThroughputChart series={series} timeRange="1h" />);

    expect(screen.getByText(emptyMessage)).toBeInTheDocument();
  });

  it('hides the empty message when a series has points', () => {
    renderWithProviders(
      <ThroughputChart
        series={[
          { label: 'Sidecar', color: '#6366F1', data: null },
          { ...proxyMode, data: [{ timestamp: 1_700_000_000, value: 12 }] },
        ]}
        timeRange="1h"
      />
    );

    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument();
  });
});
