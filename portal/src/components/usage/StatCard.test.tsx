// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import { StatCard } from './StatCard';

describe('StatCard', () => {
  it('renders a loading placeholder and hides the title and value', () => {
    const { container } = renderWithProviders(
      <StatCard title="Total calls" value={42} isLoading />
    );

    expect(container.firstElementChild).not.toBeEmptyDOMElement();
    expect(screen.queryByText('Total calls')).not.toBeInTheDocument();
    expect(screen.queryByText('42')).not.toBeInTheDocument();
  });

  it('renders the title and numeric value', () => {
    renderWithProviders(<StatCard title="Total calls" value={42} />);

    expect(screen.getByText('Total calls')).toBeVisible();
    expect(screen.getByText('42')).toBeVisible();
  });

  it('renders a formatted value and shows the subtitle and icon only when provided', () => {
    const { rerender } = renderWithProviders(
      <StatCard
        title="Success rate"
        value="98%"
        subtitle="This week"
        icon={
          <span role="img" aria-label="Usage icon">
            📊
          </span>
        }
      />
    );

    expect(screen.getByText('98%')).toBeVisible();
    expect(screen.getByText('This week')).toBeVisible();
    expect(screen.getByRole('img', { name: 'Usage icon' })).toBeVisible();

    rerender(<StatCard title="Success rate" value="98%" />);

    expect(screen.queryByText('This week')).not.toBeInTheDocument();
    expect(screen.queryByRole('img', { name: 'Usage icon' })).not.toBeInTheDocument();
  });

  it.each([
    { isPositive: true, label: '↑ 12%' },
    { isPositive: false, label: '↓ 12%' },
  ])('renders $label using the absolute trend value', ({ isPositive, label }) => {
    renderWithProviders(
      <StatCard title="Total calls" value={42} trend={{ value: -12, isPositive }} />
    );

    expect(screen.getByText(label)).toBeVisible();
  });
});
