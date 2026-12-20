import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../../test/helpers';
import { LatencyHistogram } from './LatencyHistogram';

const emptyMessage = 'No latency distribution data';

describe('LatencyHistogram', () => {
  it.each([
    { scenario: 'no buckets', buckets: [] },
    {
      scenario: 'only zero-count buckets',
      buckets: [
        { label: '0-1ms', count: 0 },
        { label: '1-2ms', count: 0 },
      ],
    },
  ])('shows the empty message with $scenario', ({ buckets }) => {
    renderWithProviders(<LatencyHistogram buckets={buckets} />);

    expect(screen.getByText(emptyMessage)).toBeInTheDocument();
  });

  it('hides the empty message when a bucket has requests', () => {
    renderWithProviders(
      <LatencyHistogram
        buckets={[
          { label: '0-1ms', count: 0 },
          { label: '1-2ms', count: 4 },
        ]}
      />
    );

    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument();
  });
});
