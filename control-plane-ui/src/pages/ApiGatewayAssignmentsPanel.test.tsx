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
const devPages = [[], [dev], [dev], [], [{ ...dev, id: 'later', display_name: 'Later' }]];
const gateway = mockGatewayInstance({ environment: 'staging', tenant_id: 'acme' });
const payload = { gateway_id: gateway.id, environment: 'staging' };
const assignment = { ...payload, id: 'a1', gateway_name: 'edge', auto_deploy: true };
const failure = (status: number, detail: string) => () => HttpResponse.json({ detail }, { status });
const list = (items: unknown[], total = items.length) => HttpResponse.json({ items, total });
const server = setupServer(
  http.get(endpoint, () => list([assignment])),
  http.get('*/v1/admin/gateways', ({ request }) => {
    const q = new URL(request.url).searchParams;
    if (q.get('environment') === 'dev') return list(devPages[Number(q.get('page')) - 1] ?? []);
    if (q.get('tenant_id') !== 'acme' || q.get('environment') !== 'staging') return list([]);
    const shared = { ...gateway, tenant_id: null, id: 'shared', display_name: 'Shared' };
    const foreign = { ...gateway, tenant_id: 'other', display_name: 'Foreign' };
    const items = [
      ...Array.from({ length: 98 }, (_, i) => ({ ...foreign, id: `f${i}` })),
      { ...shared, id: 'hidden', visibility: { tenant_ids: ['other'] }, display_name: 'Hidden' },
      { ...shared, visibility: { tenant_ids: ['acme'] } },
    ];
    return list(q.get('page') === '2' ? [gateway] : items, 101);
  })
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
afterEach(() => server.resetHandlers());
afterEach(() => vi.restoreAllMocks());
const renderPanel = (canDeploy = true) =>
  renderWithProviders(<Panel tenantId="acme" apiId="catalog-1" canDeploy={canDeploy} />);
async function addAssignment(autoDeploy: boolean) {
  renderPanel();
  expect(await screen.findByText(dev.display_name)).toBeVisible();
  await userEvent.click(await screen.findByText('Check gateways from page 5'));
  expect(await screen.findByText('Later')).toBeVisible();
  await userEvent.selectOptions(screen.getByLabelText('Environment'), 'staging');
  const option = await screen.findByText(gateway.display_name);
  await userEvent.selectOptions(screen.getByLabelText('Gateway'), option);
  if (autoDeploy) await userEvent.click(screen.getByLabelText('Auto-deploy'));
  await userEvent.click(screen.getByText('Add assignment'));
}
it('lists assignments without editing controls when deployment is disabled', async () => {
  renderPanel(false);
  expect(await screen.findByRole('listitem')).toHaveTextContent(/Staging.*edge.*Enabled/);
  for (const r of ['button', 'combobox', 'checkbox']) expect(screen.queryByRole(r)).toBeNull();
});
it.each([true, false])('assigns a page 2 gateway with auto-deploy %s', async (auto_deploy) => {
  const create = vi.spyOn(apiService, 'createApiGatewayAssignment');
  const remove = vi.spyOn(apiService, 'deleteApiGatewayAssignment');
  const saved = { ...assignment, auto_deploy };
  server.use(
    http.get(endpoint, () => list([]), { once: true }),
    http.get(endpoint, () => list([saved])),
    http.post(endpoint, () => HttpResponse.json(saved)),
    http.delete(endpoint + '/a1', () => new HttpResponse(null, { status: 204 }))
  );
  await addAssignment(auto_deploy);
  expect(await screen.findByText(auto_deploy ? /Enabled/ : /Disabled/)).toBeVisible();
  expect(screen.getByText('Shared')).toBeVisible();
  expect(screen.queryByText(/Foreign|Hidden/)).toBeNull();
  expect(create).toHaveBeenCalledWith('acme', 'catalog-1', { ...payload, auto_deploy });
  server.use(http.get(endpoint, () => list([])));
  await userEvent.click(screen.getByText('Remove'));
  expect(remove).not.toHaveBeenCalled();
  await userEvent.click(screen.getByText('Confirm'));
  expect(await screen.findByText('No gateway assignments.')).toBeVisible();
  expect(remove).toHaveBeenCalledWith('acme', 'catalog-1', 'a1');
});
it('shows server details on failure and clears them on edit', async () => {
  server.use(http.post(endpoint, failure(409, 'Already assigned')));
  await addAssignment(true);
  expect(await screen.findByRole('alert')).toHaveTextContent('Already assigned');
  await userEvent.click(screen.getByLabelText('Auto-deploy'));
  expect(screen.queryByRole('alert')).toBeNull();
  server.use(http.delete(endpoint + '/a1', failure(403, 'Removal denied')));
  await userEvent.click(screen.getByText('Remove'));
  await userEvent.click(screen.getByText('Confirm'));
  expect(await screen.findByRole('alert')).toHaveTextContent('Removal denied');
  expect(screen.getByText('edge')).toBeVisible();
});
