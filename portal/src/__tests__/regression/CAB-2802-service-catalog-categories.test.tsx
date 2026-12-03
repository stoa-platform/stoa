// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ServiceCatalog } from '../../pages/services/ServiceCatalog';
import { mockAPI, renderWithProviders } from '../../test/helpers';

vi.mock('../../hooks/useAPIs', () => ({
  useAPIs: () => ({
    data: {
      items: [
        mockAPI({ id: 'api-1', name: 'Payment API', category: 'Finance' }),
        mockAPI({ id: 'api-2', name: 'User Directory', category: 'Identity' }),
      ],
      total: 2,
    },
    isLoading: false,
    isError: false,
  }),
}));

describe('regression/CAB-2802', () => {
  it('announces category expansion and toggles only the focused category with the keyboard', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ServiceCatalog />, { route: '/services' });

    const financeButton = screen.getByRole('button', { name: /Finance/ });
    const identityButton = screen.getByRole('button', { name: /Identity/ });

    expect(financeButton).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: /Payment API/ })).toBeVisible();
    expect(identityButton).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: /User Directory/ })).toBeVisible();

    financeButton.focus();
    expect(financeButton).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(financeButton).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByRole('link', { name: /Payment API/ })).not.toBeInTheDocument();
    expect(identityButton).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: /User Directory/ })).toBeVisible();

    await user.keyboard(' ');

    expect(financeButton).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: /Payment API/ })).toBeVisible();
    expect(identityButton).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByRole('link', { name: /User Directory/ })).toBeVisible();
  });
});
