// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { RecentActivity } from '../../components/dashboard/RecentActivity';
import { mockDashboardActivity, renderWithProviders } from '../../test/helpers';

describe('regression/recent-activity-invalid-date', () => {
  it.each(['', 'not-a-date'])('keeps the title and shows a dash for %j', (timestamp) => {
    const [item] = mockDashboardActivity();
    renderWithProviders(<RecentActivity activity={[{ ...item, timestamp }]} />);

    expect(screen.getByText(item.title)).toBeInTheDocument();
    expect(screen.queryByText('Invalid Date')).not.toBeInTheDocument();
    expect(screen.getByText('—')).toBeInTheDocument();
  });
});
