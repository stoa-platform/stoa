// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import { Consumers } from '@/pages/Consumers';
import { createAuthMock, mockTenant, renderWithProviders } from '@/test/helpers';

vi.mock('react-oidc-context', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('@/contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev', activeConfig: { mode: 'full' } }),
}));
vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({ success: vi.fn(), error: vi.fn() }),
}));

const tenant = mockTenant();
const consumers = Array.from({ length: 40 }, (_, index) => ({
  id: `consumer-${index + 1}`,
  tenant_id: tenant.id,
  external_id: `ext-${index + 1}`,
  name: `Consumer ${index + 1}`,
  email: `consumer${index + 1}@example.com`,
  status: 'active',
}));

vi.mock('@/services/api', () => ({
  apiService: {
    getTenants: async () => [tenant],
    getConsumers: async () => consumers,
  },
}));

describe('regression/CAB-3167', () => {
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => vi.restoreAllMocks());

  it('scopes select all to visible consumers across pages', async () => {
    const user = userEvent.setup();
    renderWithProviders(<Consumers />);

    const selectAll = () =>
      screen.getByRole('checkbox', { name: 'Select all displayed consumers' });
    const visibleRows = (checked: boolean) =>
      screen.getAllByRole('checkbox', { name: /^Select consumer /, checked });

    expect(await screen.findByText('Page 1 of 2')).toBeInTheDocument();
    await user.click(selectAll());
    expect(selectAll()).toBeChecked();
    expect(visibleRows(true)).toHaveLength(20);

    await user.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(selectAll()).not.toBeChecked();
    expect(visibleRows(false)).toHaveLength(20);

    await user.click(selectAll());
    expect(selectAll()).toBeChecked();
    expect(visibleRows(true)).toHaveLength(20);
    expect(screen.getByText('40 selected')).toBeInTheDocument();

    await user.click(selectAll());
    expect(selectAll()).not.toBeChecked();
    expect(visibleRows(false)).toHaveLength(20);
    expect(screen.getByText('20 selected')).toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Previous' }));
    expect(screen.getByText('Page 1 of 2')).toBeInTheDocument();
    expect(selectAll()).toBeChecked();
    expect(visibleRows(true)).toHaveLength(20);
  });
});
