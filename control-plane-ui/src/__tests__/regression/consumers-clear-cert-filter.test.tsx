// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import { EnvironmentProvider } from '@/contexts/EnvironmentContext';
import { Consumers } from '@/pages/Consumers';
import { createAuthMock, mockTenant, renderWithProviders } from '@/test/helpers';

vi.mock('react-oidc-context', () => ({ useAuth: () => ({ user: null }) }));

const tenant = mockTenant();
const consumer = {
  id: 'consumer-1',
  tenant_id: tenant.id,
  external_id: 'ext-001',
  name: 'Test consumer',
  email: 'consumer@example.com',
  status: 'active',
};

const server = setupServer(
  http.get('*/v1/tenants', () => HttpResponse.json([tenant])),
  http.get(`*/v1/consumers/${tenant.id}`, () => HttpResponse.json({ items: [consumer] }))
);

describe('regression/consumers-clear-cert-filter', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => vi.restoreAllMocks());

  it('clears Expiring Soon and restores the hidden consumer', async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <EnvironmentProvider>
        <ToastProvider>
          <Consumers />
        </ToastProvider>
      </EnvironmentProvider>
    );

    expect(await screen.findByText(consumer.name)).toBeInTheDocument();
    const certificate = screen.getByRole('combobox', { name: 'Certificate' });
    await user.selectOptions(certificate, 'expiring');
    expect(certificate).toHaveValue('expiring');
    expect(screen.queryByText(consumer.name)).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Clear filters' }));
    expect(certificate).toHaveValue('');
    expect(screen.getByText(consumer.name)).toBeInTheDocument();
  });
});
