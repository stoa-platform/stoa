import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { Contracts } from '../../pages/Contracts';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('tenant-admin'),
}));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => vi.useFakeTimers({ shouldAdvanceTime: true }));
afterEach(() => {
  server.resetHandlers();
  vi.useRealTimers();
});
afterAll(() => server.close());

const tenantId = createAuthMock('tenant-admin').user.tenant_id;
const contract = {
  id: '7b0c5a51-3f0e-4c56-9a53-0d3f3f1f9a11',
  tenant_id: tenantId,
  name: 'payments',
  display_name: 'Payments',
  version: '1.0.0',
  status: 'published',
  bindings: [],
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

/** Deletes the contract from the page and returns the notification that the user sees. */
async function deleteContract(answer: () => Response) {
  const contractsUrl = `${config.api.baseUrl}/v1/tenants/${tenantId}/contracts`;
  let deleted = false;
  server.use(
    http.get(contractsUrl, () =>
      HttpResponse.json(deleted ? { items: [], total: 0 } : { items: [contract], total: 1 })
    ),
    http.delete(`${contractsUrl}/${contract.id}`, () => {
      deleted = true;
      return answer();
    })
  );
  const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
  renderWithProviders(
    <ToastProvider>
      <Contracts />
    </ToastProvider>
  );
  await user.click(await screen.findByTitle('Delete'));
  await user.click(
    within(await screen.findByRole('dialog')).getByRole('button', { name: /^delete$/i })
  );
  expect(await screen.findByText('No contracts configured')).toBeVisible();
  return screen.getByRole('alert');
}

const withGateways = (gateways: Record<string, string>) => () =>
  HttpResponse.json({ id: contract.id, name: contract.name, gateways });

describe('regression/contract-delete-gateways', () => {
  const warning = 'Contract deleted, but gateways may still serve it';
  const key = `"${tenantId}:payments"`;
  const served = `A contract with the same tenant and name (${key}) is still served by:`;
  const notChecked = `These gateways could not be checked and may still serve ${key}:`;
  const nothingDeleted = 'Nothing was deleted on the gateways.';

  it.each([
    {
      name: 'the gateways that serve it, in a stable order',
      gateways: { 'edge-2': 'served', 'edge-1': 'served', 'edge-3': 'not_found' },
      details: `${served} edge-1, edge-2. ${nothingDeleted}`,
    },
    {
      name: 'the gateways that could not be read',
      gateways: { 'edge-1': 'not_checked' },
      details: `${notChecked} edge-1. ${nothingDeleted}`,
    },
    {
      name: 'both kinds of gateways',
      gateways: { 'edge-1': 'not_checked', 'edge-2': 'served' },
      details: `${served} edge-2. ${notChecked} edge-1. ${nothingDeleted}`,
    },
    {
      name: 'a gateway in a state that the Console does not know',
      gateways: { 'edge-1': 'draining' },
      details: `${notChecked} edge-1. ${nothingDeleted}`,
    },
  ])('names $name', async ({ gateways, details }) => {
    const alert = await deleteContract(withGateways(gateways));

    expect(within(alert).getByText(warning)).toBeVisible();
    expect(within(alert).getByText(details)).toBeVisible();
  });

  it.each([
    { name: 'no replica that answered serves it', answer: withGateways({ 'edge-1': 'not_found' }) },
    { name: 'no gateway is listed', answer: withGateways({}) },
    {
      name: 'an older API answers 204 without a body',
      answer: () => new HttpResponse(null, { status: 204 }),
    },
  ])('only says that the contract is deleted when $name', async ({ answer }) => {
    const alert = await deleteContract(answer);

    expect(alert).toHaveTextContent(/^Contract deleted$/);
  });

  it('keeps the warning until the user closes it, since it cannot be shown again', async () => {
    const alert = await deleteContract(withGateways({ 'edge-1': 'served' }));

    act(() => vi.advanceTimersByTime(60_000));

    expect(alert).toBeVisible();
    expect(within(alert).getByText(warning)).toBeVisible();
  });
});
