// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { render, screen, within } from '@testing-library/react';
import { StatusMix, type StatusMixEntry } from './StatusMix';

const entries: StatusMixEntry[] = [
  { statusClass: '2xx', label: '2xx Success', count: 750 },
  { statusClass: '3xx', label: '3xx Redirects', count: 0 },
  { statusClass: '4xx', label: '4xx Client', count: 200 },
  { statusClass: '5xx', label: '5xx Failures', count: 50 },
];

describe('StatusMix', () => {
  it.each([
    { scenario: 'no entries', entries: [] },
    { scenario: 'a zero total', entries: entries.map((entry) => ({ ...entry, count: 0 })) },
    {
      scenario: 'a negative total',
      entries: [
        { statusClass: '2xx', label: '2xx Success', count: 1 },
        { statusClass: '5xx', label: '5xx Failures', count: -2 },
      ] satisfies StatusMixEntry[],
    },
  ])('renders the empty state with $scenario', ({ entries }) => {
    render(<StatusMix entries={entries} />);

    expect(screen.getByText('No status mix data in this period')).toBeInTheDocument();
    expect(screen.queryByTestId('status-mix-chart')).not.toBeInTheDocument();
  });

  it('renders exactly one bar segment for each positive count', () => {
    render(<StatusMix entries={entries} />);

    expect(screen.getAllByTestId(/^status-mix-segment-/)).toHaveLength(3);
    expect(screen.getByTestId('status-mix-segment-2xx')).toBeInTheDocument();
    expect(screen.getByTestId('status-mix-segment-4xx')).toBeInTheDocument();
    expect(screen.getByTestId('status-mix-segment-5xx')).toBeInTheDocument();
    expect(screen.queryByTestId('status-mix-segment-3xx')).not.toBeInTheDocument();
  });

  it('shows segment labels at and above 8% and hides them just below 8%', () => {
    render(
      <StatusMix
        entries={[
          { statusClass: '2xx', label: '2xx Success', count: 840.1 },
          { statusClass: '4xx', label: '4xx Client', count: 80 },
          { statusClass: '5xx', label: '5xx Failures', count: 79.9 },
        ]}
      />
    );

    expect(screen.getByTestId('status-mix-segment-2xx')).toHaveTextContent(/^2xx$/);
    expect(screen.getByTestId('status-mix-segment-4xx')).toHaveTextContent(/^4xx$/);
    const failures = screen.getByTestId('status-mix-segment-5xx');
    expect(failures).toBeEmptyDOMElement();
    expect(failures).toHaveAttribute('title', '5xx Failures: 80 requests (8.0%)');
  });

  it('lists every entry with its count and one-decimal share, including zero counts', () => {
    render(<StatusMix entries={entries} />);

    const items = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(items).toHaveLength(4);
    [
      ['2xx', '2xx Success', '750', '75.0%'],
      ['3xx', '3xx Redirects', '0', '0.0%'],
      ['4xx', '4xx Client', '200', '20.0%'],
      ['5xx', '5xx Failures', '50', '5.0%'],
    ].forEach(([statusClass, label, count, share], index) => {
      const item = within(items[index]);
      expect(item.getByText(label)).toBeInTheDocument();
      expect(item.getByText(count)).toBeInTheDocument();
      expect(item.getByTestId(`status-mix-share-${statusClass}`).textContent).toBe(share);
    });
  });

  it('abbreviates counts in the thousands and rounds smaller counts', () => {
    render(
      <StatusMix
        entries={[
          { statusClass: '2xx', label: '2xx Success', count: 1500 },
          { statusClass: '3xx', label: '3xx Redirects', count: 1000 },
          { statusClass: '4xx', label: '4xx Client', count: 499.6 },
        ]}
      />
    );

    const [success, redirects, client] = within(screen.getByRole('list')).getAllByRole('listitem');
    expect(within(success).getByText('1.5K')).toBeInTheDocument();
    expect(within(redirects).getByText('1.0K')).toBeInTheDocument();
    expect(within(client).getByText('500')).toBeInTheDocument();
    expect(screen.getByTestId('status-mix-segment-2xx')).toHaveAttribute(
      'title',
      '2xx Success: 1.5K requests (50.0%)'
    );
    expect(screen.getByTestId('status-mix-segment-4xx')).toHaveAttribute(
      'title',
      '4xx Client: 500 requests (16.7%)'
    );
  });
});
