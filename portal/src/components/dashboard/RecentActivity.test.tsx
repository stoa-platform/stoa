import { screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { mockDashboardActivity, renderWithProviders } from '../../test/helpers';
import type { RecentActivityItem } from '../../types';
import { RecentActivity } from './RecentActivity';

describe('RecentActivity', () => {
  const [subscription, apiCall] = mockDashboardActivity();
  const olderTimestamp = '2026-02-10T12:00:00Z';

  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-02-17T12:00:00Z'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows three skeleton rows and hides existing activity while loading', () => {
    const { container } = renderWithProviders(
      <RecentActivity activity={[subscription]} isLoading />
    );

    expect(container.querySelectorAll('.animate-pulse')).toHaveLength(3);
    expect(screen.queryByText(subscription.title)).not.toBeInTheDocument();
    expect(screen.queryByText('No recent activity')).not.toBeInTheDocument();
  });

  it('shows the empty state when there are no activity items', () => {
    renderWithProviders(<RecentActivity activity={[]} />);

    expect(screen.getByText('No recent activity')).toBeInTheDocument();
  });

  it('renders item titles and shows descriptions only when provided', () => {
    renderWithProviders(
      <RecentActivity activity={[subscription, { ...apiCall, description: undefined }]} />
    );

    expect(screen.getByText(subscription.title).parentElement).toContainElement(
      screen.getByText(subscription.description)
    );
    expect(screen.getByText(apiCall.title).parentElement).toHaveTextContent(/^API Call$/);
  });

  it.each([
    ['2026-02-17T11:59:01Z', 'Just now'],
    ['2026-02-17T11:59:00Z', '1m ago'],
    ['2026-02-17T11:00:01Z', '59m ago'],
    ['2026-02-17T11:00:00Z', '1h ago'],
    ['2026-02-16T12:00:01Z', '23h ago'],
    ['2026-02-16T12:00:00Z', '1d ago'],
    ['2026-02-10T12:00:01Z', '6d ago'],
    [olderTimestamp, new Date(olderTimestamp).toLocaleDateString()],
  ])('formats activity at %s as %s', (timestamp, expectedTime) => {
    renderWithProviders(<RecentActivity activity={[{ ...apiCall, timestamp }]} />);

    expect(screen.getByText(expectedTime)).toBeInTheDocument();
  });

  it('uses the API call icon and colors for an unknown activity type', () => {
    const item = { ...apiCall, type: 'unrecognized.event' as RecentActivityItem['type'] };
    renderWithProviders(<RecentActivity activity={[item]} />);

    const row = screen.getByText(item.title).parentElement?.parentElement;
    const icon = row?.querySelector('svg.lucide-activity');
    expect(icon).toHaveClass('text-cyan-600');
    expect(icon?.parentElement).toHaveClass('bg-cyan-100');
  });

  it('links to the usage page from the header', () => {
    renderWithProviders(<RecentActivity activity={[]} />);

    expect(screen.getByRole('link', { name: 'View all' })).toHaveAttribute('href', '/usage');
  });
});
