import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { apiService } from '../services/api';
import { mockGatewayInstance, renderWithProviders } from '../test/helpers';
import { ApiGatewayAssignmentsPanel as Panel } from './ApiGatewayAssignmentsPanel';
const endpoint = '*/v1/tenants/acme/apis/catalog-1/gateway-assignments';
const dev = mockGatewayInstance({ id: 'dev', display_name: 'Dev gateway' });
const devPages = [[], [dev], [dev], [], [dev, { ...dev, id: 'later', display_name: 'Later' }]];
const gateway = mockGatewayInstance({ environment: 'staging', tenant_id: 'acme' });
const payload = { gateway_id: gateway.id, environment: 'staging', auto_deploy: true };
const later = { gateway_id: 'later', environment: 'dev', auto_deploy: true };
const assignment = { ...payload, id: 'a1', gateway_name: 'edge' };
const failure = (status: number, detail: string) => () => HttpResponse.json({ detail }, { status });
const list = (items: unknown[]) => HttpResponse.json({ items, total: items.length });
const server = setupServer(
  http.get(endpoint, () => list([assignment])),
  http.get('*/v1/admin/gateways', ({ request }) => {
    const q = new URL(request.url).searchParams;
    if (q.get('environment') === 'dev') return list(devPages[Number(q.get('page')) - 1] ?? []);
    if (q.get('tenant_id') !== 'acme' || q.get('environment') !== 'staging') return list([]);
    const shared = { ...gateway, tenant_id: null, id: 'shared', display_name: 'Shared' };
    if (q.get('page') === '2') return list([gateway]);
    return list([
      { ...gateway, id: 'foreign', tenant_id: 'other', display_name: 'Foreign' },
      { ...shared, id: 'hidden', visibility: { tenant_ids: ['other'] }, display_name: 'Hidden' },
      { ...shared, visibility: { tenant_ids: ['acme'] } },
    ]);
  })
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
afterEach(() => server.resetHandlers());
afterEach(() => vi.restoreAllMocks());
const renderPanel = (canDeploy = true) =>
  renderWithProviders(<Panel tenantId="acme" apiId="catalog-1" canDeploy={canDeploy} />);
async function addAssignment(input = payload) {
  renderPanel();
  expect(await screen.findByText(dev.display_name)).toBeVisible();
  for (const n of [3, 5])
    await userEvent.click(await screen.findByText(`Check gateways from page ${n}`));
  expect(await screen.findByText('Later')).toBeVisible();
  expect(screen.getAllByText(dev.display_name)).toHaveLength(1);
  await userEvent.selectOptions(screen.getByLabelText('Environment'), input.environment);
  const name = input.environment === 'dev' ? 'Later' : gateway.display_name;
  await userEvent.selectOptions(screen.getByLabelText('Gateway'), await screen.findByText(name));
  if (input.auto_deploy) await userEvent.click(screen.getByLabelText('Auto-deploy'));
  await userEvent.click(screen.getByText('Add assignment'));
}
it('lists assignments without editing controls when deployment is disabled', async () => {
  renderPanel(false);
  expect(await screen.findByRole('listitem')).toHaveTextContent(/Staging.*edge.*Enabled/);
  for (const r of ['button', 'combobox', 'checkbox']) expect(screen.queryByRole(r)).toBeNull();
});
const cases = [payload, { ...payload, auto_deploy: false }, later];
it.each(cases)('assigns $gateway_id with auto-deploy $auto_deploy', async (input) => {
  const create = vi.spyOn(apiService, 'createApiGatewayAssignment');
  const remove = vi.spyOn(apiService, 'deleteApiGatewayAssignment');
  const saved = { ...assignment, ...input };
  server.use(
    http.get(endpoint, () => list([]), { once: true }),
    http.get(endpoint, () => list([saved])),
    http.post(endpoint, () => HttpResponse.json(saved)),
    http.delete(endpoint + '/a1', () => new HttpResponse(null, { status: 204 }))
  );
  await addAssignment(input);
  expect(await screen.findByText(input.auto_deploy ? /Enabled/ : /Disabled/)).toBeVisible();
  expect(screen.getByText(input.environment === 'dev' ? 'Later' : 'Shared')).toBeVisible();
  expect(screen.queryByText(/Foreign|Hidden/)).toBeNull();
  expect(create).toHaveBeenCalledWith('acme', 'catalog-1', input);
  server.use(http.get(endpoint, () => list([])));
  await userEvent.click(screen.getByText('Remove'));
  expect(remove).not.toHaveBeenCalled();
  await userEvent.click(screen.getByText('Confirm'));
  expect(await screen.findByText('No gateway assignments.')).toBeVisible();
  expect(remove).toHaveBeenCalledWith('acme', 'catalog-1', 'a1');
});
it('shows server details on failure and clears them on edit', async () => {
  server.use(http.post(endpoint, failure(409, 'Already assigned')));
  await addAssignment();
  expect(await screen.findByRole('alert')).toHaveTextContent('Already assigned');
  await userEvent.click(screen.getByLabelText('Auto-deploy'));
  expect(screen.queryByRole('alert')).toBeNull();
  server.use(http.delete(endpoint + '/a1', failure(403, 'Removal denied')));
  await userEvent.click(screen.getByText('Remove'));
  await userEvent.click(screen.getByText('Confirm'));
  expect(await screen.findByRole('alert')).toHaveTextContent('Removal denied');
  expect(screen.getByText('edge')).toBeVisible();
});
