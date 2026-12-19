// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { UsageStats } from '../../components/tools/UsageStats';
import { renderWithProviders } from '../../test/helpers';

describe('regression/UsageStats', () => {
  it.each(['bad-date', ' '])('shows an em dash for lastCalledAt "%s"', (lastCalledAt) => {
    renderWithProviders(<UsageStats stats={{ callsThisMonth: 1, lastCalledAt }} />);

    expect(screen.getByText('—')).toBeInTheDocument();
  });
});
