// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { QuotaBar } from '../../components/usage/QuotaBar';
import { renderWithProviders } from '../../test/helpers';

it('shows zero usage and an empty quota bar for negative usage', () => {
  const { container } = renderWithProviders(<QuotaBar used={-1} limit={10} />);
  const bar = container.querySelector('[style*="width"]');

  expect(screen.getByText('0% — 0 / 10')).toBeInTheDocument();
  expect(bar).toHaveStyle({ width: '0%' });
});
