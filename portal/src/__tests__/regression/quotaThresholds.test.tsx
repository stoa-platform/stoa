// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { QuotaBar } from '../../components/usage/QuotaBar';
import { renderWithProviders } from '../../test/helpers';

describe('regression/quota-thresholds', () => {
  it.each([
    { used: 290, percent: '29%', color: 'bg-emerald-500' },
    { used: 599, percent: '59%', color: 'bg-emerald-500' },
    { used: 600, percent: '60%', color: 'bg-amber-500' },
    { used: 799, percent: '79%', color: 'bg-amber-500' },
    { used: 800, percent: '80%', color: 'bg-red-500' },
    { used: 999, percent: '99%', color: 'bg-red-500' },
    { used: 1000, percent: '100%', color: 'bg-red-500' },
  ])('shows $percent with the correct color at $used of 1000', ({ used, percent, color }) => {
    const { container } = renderWithProviders(<QuotaBar used={used} limit={1000} />);
    const bar = container.querySelector('[style*="width"]');

    expect(screen.getByText(new RegExp(`^${percent}`))).toBeInTheDocument();
    expect(bar).toHaveStyle({ width: percent });
    expect(bar).toHaveClass(color);
  });
});
