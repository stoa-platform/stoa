import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { mockDashboardStats, renderWithProviders } from '../../test/helpers';
import { DashboardStats } from './DashboardStats';

describe('DashboardStats', () => {
  const stats = mockDashboardStats();
  const cards = [
    { title: 'Tools Available', value: stats.tools_available },
    { title: 'Active Subscriptions', value: stats.active_subscriptions },
    { title: 'API Calls', value: stats.api_calls_this_week },
  ];

  it('shows the localized value for each stat card', () => {
    renderWithProviders(<DashboardStats stats={stats} />);

    for (const { title, value } of cards) {
      expect(screen.getByText(title).previousElementSibling?.textContent).toBe(
        value.toLocaleString()
      );
    }
  });

  it('shows a dash on each card when stats are null', () => {
    renderWithProviders(<DashboardStats stats={null} />);

    expect(screen.getAllByText('—')).toHaveLength(cards.length);
  });

  it('shows three skeleton cards and hides stat values while loading', () => {
    const { container } = renderWithProviders(<DashboardStats stats={stats} isLoading />);

    expect(container.querySelectorAll('.animate-pulse')).toHaveLength(cards.length);
    for (const { value } of cards) {
      expect(container.textContent).not.toContain(value.toLocaleString());
    }
  });

  it('shows absolute trend percentages with screen-reader-only direction labels', () => {
    renderWithProviders(<DashboardStats stats={{ ...stats, tools_trend: 12, calls_trend: -7 }} />);

    const increase = screen.getByText('increase');
    expect(increase).toHaveClass('sr-only');
    expect(increase.parentElement).toContainElement(screen.getByText('12%'));

    const decrease = screen.getByText('decrease');
    expect(decrease).toHaveClass('sr-only');
    expect(decrease.parentElement).toContainElement(screen.getByText('7%'));
  });

  it('omits trend indicators for zero and undefined trends', () => {
    renderWithProviders(<DashboardStats stats={{ ...stats, tools_trend: 0 }} />);

    expect(screen.queryByText(/\d+%/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^(increase|decrease)$/)).not.toBeInTheDocument();
  });
});
