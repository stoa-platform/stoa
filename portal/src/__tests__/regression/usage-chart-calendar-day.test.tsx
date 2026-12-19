// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { UsageChart } from '../../components/usage/UsageChart';
import { renderWithProviders } from '../../test/helpers';

describe('regression/usage-chart-calendar-day', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllEnvs();
  });

  it('keeps API dates on their calendar weekdays in Los Angeles', () => {
    vi.stubEnv('TZ', 'America/Los_Angeles');
    // Give the responsive chart a layout in jsdom.
    vi.spyOn(Element.prototype, 'clientWidth', 'get').mockReturnValue(640);
    vi.spyOn(Element.prototype, 'clientHeight', 'get').mockReturnValue(160);

    renderWithProviders(
      <UsageChart
        data={[
          { date: '2026-01-06', calls: 10 },
          { date: '2026-01-07', calls: 20 },
        ]}
      />
    );

    const labels = screen.getAllByText(/^(Mon|Tue|Wed)$/);
    expect(labels.map((label) => label.textContent)).toEqual(['Tue', 'Wed']);
  });
});
