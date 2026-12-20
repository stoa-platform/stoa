import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { GatewayRegistrationForm } from '../../pages/Gateways/GatewayRegistrationForm';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

it('shows the validation message and preserves the gateway name after a 422', async () => {
  const msg = 'Gateway name must be at most 20 characters';
  server.use(
    http.post(`${config.api.baseUrl}/v1/admin/gateways`, () =>
      HttpResponse.json(
        { detail: [{ loc: ['body', 'name'], type: 'string_too_long', msg }] },
        { status: 422 }
      )
    )
  );

  const onCreated = vi.fn();
  renderWithProviders(<GatewayRegistrationForm onCreated={onCreated} onCancel={vi.fn()} />);
  const name = 'production-gateway-west';
  fireEvent.change(screen.getByLabelText(/^Name/), { target: { value: name } });
  fireEvent.change(screen.getByLabelText(/Display Name/), { target: { value: 'West' } });
  fireEvent.change(screen.getByLabelText(/Admin API URL/), {
    target: { value: 'https://west.example.com' },
  });
  fireEvent.click(screen.getByRole('button', { name: 'Register Gateway' }));

  expect(await screen.findByText(msg)).toBeVisible();
  expect(screen.getByRole('button', { name: 'Register Gateway' })).toBeEnabled();
  expect(screen.getByLabelText(/^Name/)).toHaveValue(name);
  expect(onCreated).not.toHaveBeenCalled();
});
