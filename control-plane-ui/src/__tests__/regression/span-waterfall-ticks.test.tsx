// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { it, expect } from 'vitest';
import { SpanWaterfall } from '../../pages/APIMonitoring';
import { renderWithProviders } from '../../test/helpers';

it('renders distinct, evenly spaced waterfall ticks for a 1 ms transaction', () => {
  const { getByText } = renderWithProviders(
    <SpanWaterfall
      totalDurationMs={1}
      spans={[
        {
          name: 'Request',
          service: 'gateway',
          status: 'success',
          start_offset_ms: 0,
          duration_ms: 0.8,
        },
      ]}
    />
  );

  ['0ms', '0.25ms', '0.5ms', '0.75ms', '1ms'].forEach((label, index) => {
    expect(getByText(label)).toHaveStyle({ left: `${index * 25}%` });
  });
});
