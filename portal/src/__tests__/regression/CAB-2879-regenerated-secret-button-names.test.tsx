// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { ServiceAccountsPage } from '../../pages/service-accounts/ServiceAccountsPage';
import { renderWithProviders } from '../../test/helpers';

const account = { id: 'sa-1', client_id: 'test-client', name: 'Test account', enabled: true };
const fakeSecret = 'fake-regenerated-value';
const server = setupServer(
  http.get('*/v1/service-accounts', () => HttpResponse.json([account])),
  http.post('*/v1/service-accounts/sa-1/regenerate-secret', () =>
    HttpResponse.json({ id: account.id, client_secret: fakeSecret })
  )
);

describe('regression/CAB-2879', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('names the copy and visibility buttons for a regenerated secret', async () => {
    const user = userEvent.setup();
    const isSecretShown = () => screen.queryByText(fakeSecret) !== null;
    renderWithProviders(<ServiceAccountsPage />);

    await user.click(await screen.findByRole('button', { name: 'Regenerate' }));
    const toggle = await screen.findByRole('button', { name: 'Show secret' });
    expect(screen.getByRole('button', { name: 'Copy secret' })).toBeEnabled();
    expect(isSecretShown()).toBe(false);

    await user.click(toggle);
    expect(toggle).toHaveAccessibleName('Hide secret');
    expect(isSecretShown()).toBe(true);

    await user.click(toggle);
    expect(toggle).toHaveAccessibleName('Show secret');
    expect(isSecretShown()).toBe(false);
  });
});
