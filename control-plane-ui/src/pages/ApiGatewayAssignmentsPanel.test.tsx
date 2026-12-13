import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { apiService } from '../services/api';
import { mockGatewayInstance, renderWithProviders } from '../test/helpers';
import { ApiGatewayAssignmentsPanel } from './ApiGatewayAssignmentsPanel';

const endpoint = '*/v1/tenants/acme/apis/catalog-1/gateway-assignments';
const gateway = mockGatewayInstance({ environment: 'staging', tenant_id: 'acme' });
const payload = { gateway_id: gateway.id, environment: 'staging', auto_deploy: true };
const assignment = { ...payload, id: 'a1', gateway_name: 'edge' };
const failure = (status: number, detail: string) => () => HttpResponse.json({ detail }, { status });
const list = (items: unknown[], total = items.length) => HttpResponse.json({ items, total });
const server = setupServer(
  http.get(endpoint, () => list([assignment])),
  http.get('*/v1/admin/gateways', ({ request }) => {
    const q = new URL(request.url).searchParams;
    if (q.get('tenant_id') !== 'acme' || q.get('environment') !== 'staging') return list([]);
    const shared = { ...gateway, tenant_id: null, id: 'shared', display_name: 'Shared' };
    const items = [
      { ...gateway, id: 'foreign', tenant_id: 'other', display_name: 'Foreign' },
      { ...shared, id: 'hidden', visibility: { tenant_ids: ['other'] }, display_name: 'Hidden' },
      { ...shared, visibility: { tenant_ids: ['acme'] } },
    ];
    return list(q.get('page') === '2' ? [gateway] : items, 101);
  })
);
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});

const api = { tenantId: 'acme', apiId: 'catalog-1' };
function renderPanel(canDeploy = true) {
  renderWithProviders(<ApiGatewayAssignmentsPanel {...api} canDeploy={canDeploy} />);
}

async function addAssignment(autoDeploy = true) {
  renderPanel();
  await userEvent.selectOptions(screen.getByLabelText('Environment'), 'staging');
  const option = await screen.findByText(gateway.display_name);
  await userEvent.selectOptions(screen.getByLabelText('Gateway'), option);
  if (autoDeploy) await userEvent.click(screen.getByLabelText('Auto-deploy'));
  await userEvent.click(screen.getByText('Add assignment'));
}

it('lists assignments without editing controls when deployment is disabled', async () => {
  renderPanel(false);
  expect(await screen.findByText('edge')).toBeVisible();
  expect(screen.getByText('Staging')).toBeVisible();
  expect(screen.getByText('Enabled')).toBeVisible();
  expect(screen.queryByRole('button')).toBeNull();
  expect(screen.queryByRole('combobox')).toBeNull();
  expect(screen.queryByRole('checkbox')).toBeNull();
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
  expect(await screen.findByText(auto_deploy ? 'Enabled' : 'Disabled')).toBeVisible();
  expect(screen.getByText('Shared')).toBeVisible();
  expect(screen.queryByText(/Foreign|Hidden/)).toBeNull();
  expect(create).toHaveBeenCalledWith('acme', 'catalog-1', { ...payload, auto_deploy });
  server.use(http.get(endpoint, () => list([])));
  await userEvent.click(screen.getByRole('button', { name: /Remove/ }));
  expect(await screen.findByText('No gateway assignments.')).toBeVisible();
  expect(remove).toHaveBeenCalledWith('acme', 'catalog-1', 'a1');
});

it('clears the server detail when editing after a failed creation', async () => {
  server.use(http.post(endpoint, failure(409, 'Already assigned')));
  await addAssignment();
  expect(await screen.findByRole('alert')).toHaveTextContent('Already assigned');
  await userEvent.click(screen.getByLabelText('Auto-deploy'));
  expect(screen.queryByRole('alert')).toBeNull();
});

it('keeps the assignment and shows the server detail on removal failure', async () => {
  server.use(http.delete(endpoint + '/a1', failure(403, 'Removal denied')));
  renderPanel();
  await userEvent.click(await screen.findByRole('button', { name: /Remove/ }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Removal denied');
  expect(screen.getByText('edge')).toBeVisible();
});
