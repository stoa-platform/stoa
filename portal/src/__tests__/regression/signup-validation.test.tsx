// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it } from 'vitest';
import { SignupPage } from '../../pages/signup/SignupPage';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

it('shows the first FastAPI validation message when signup returns HTTP 422', async () => {
  const user = userEvent.setup();
  const detail = [
    { loc: ['body', 'owner_email'], msg: 'Enter a work email address.', type: 'value_error' },
    { loc: ['body', 'name'], msg: 'Choose a longer name.', type: 'value_error' },
  ];
  server.use(
    http.post('*/v1/self-service/tenants', () => HttpResponse.json({ detail }, { status: 422 }))
  );
  renderWithProviders(<SignupPage />);

  await user.type(screen.getByLabelText('Organization name'), 'Acme');
  await user.type(screen.getByLabelText('Email'), 'user@example.com');
  await user.click(screen.getByRole('button', { name: 'Create Organization' }));

  expect((await screen.findByRole('alert')).textContent).toBe(detail[0].msg);
});
