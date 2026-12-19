// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { FeaturedAPIs } from '../../components/dashboard/FeaturedAPIs';
import { mockAPI, renderWithProviders } from '../../test/helpers';

vi.mock('../../config', () => ({
  config: { features: { enableAPICatalog: true } },
}));

vi.mock('../../hooks/useDashboard', () => ({
  useFeaturedAPIs: () => ({
    data: [
      mockAPI({ id: 'catalog/orders', name: 'Orders' }),
      mockAPI({ id: '', name: 'Stock #1' }),
    ],
    isLoading: false,
  }),
}));

describe('Featured API links', () => {
  it('uses the encoded catalog identifier when it differs from the name', () => {
    renderWithProviders(<FeaturedAPIs />);

    expect(screen.getByRole('link', { name: /Orders/ })).toHaveAttribute(
      'href',
      '/apis/catalog%2Forders'
    );
  });

  it('falls back to the encoded name when the identifier is empty', () => {
    renderWithProviders(<FeaturedAPIs />);

    expect(screen.getByRole('link', { name: /Stock #1/ })).toHaveAttribute(
      'href',
      '/apis/Stock%20%231'
    );
  });
});
