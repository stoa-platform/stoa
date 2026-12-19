// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it, vi } from 'vitest';
import { OnboardingFunnel } from '../../components/dashboard/OnboardingFunnel';
import { renderWithProviders } from '../../test/helpers';

vi.mock('../../hooks/useOnboardingAnalytics', () => ({
  useOnboardingFunnel: () => ({
    data: {
      stages: [
        { stage: 'registered', count: 100, conversion_rate: 1 },
        { stage: 'choose_use_case', count: 1, conversion_rate: 0.01 },
        { stage: 'create_app', count: 0, conversion_rate: 0 },
      ],
      total_started: 100,
      total_completed: 0,
      avg_ttftc_seconds: null,
      p50_ttftc_seconds: null,
      p90_ttftc_seconds: null,
    },
    isLoading: false,
    error: null,
  }),
  useStalledUsers: () => ({ data: [] }),
}));

describe('regression/funnel-zero', () => {
  it('applies the 2% minimum width only to stages with positive counts', () => {
    const { container } = renderWithProviders(<OnboardingFunnel />);
    const bars = container.querySelectorAll<HTMLDivElement>('div[style*="width"]');

    expect(Array.from(bars, (bar) => bar.style.width)).toEqual(['100%', '2%', '0%']);
  });
});
