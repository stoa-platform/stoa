import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { apiService } from '../services/api';
import { mockGatewayInstance, renderWithProviders } from '../test/helpers';
import { ApiGatewayAssignmentsPanel } from './ApiGatewayAssignmentsPanel';

const endpoint = '*/v1/tenants/acme/apis/catalog-1/gateway-assignments';
const gateway = mockGatewayInstance({ environment: 'staging' });
const payload = { gateway_id: gateway.id, environment: 'staging', auto_deploy: true };
const assignment = { ...payload, id: 'a1', gateway_name: 'edge' };
const empty = () => HttpResponse.json({ items: [], total: 0 });
const failure = (status: number, detail: string) => () => HttpResponse.json({ detail }, { status });
const server = setupServer(
  http.get(endpoint, () => HttpResponse.json({ items: [assignment], total: 1 })),
  http.get('*/v1/admin/gateways', () => HttpResponse.json({ items: [gateway] }))
);

function renderPanel(canDeploy = true) {
  renderWithProviders(
    <ApiGatewayAssignmentsPanel tenantId="acme" apiId="catalog-1" canDeploy={canDeploy} />
  );
  return userEvent.setup();
}

async function addAssignment(autoDeploy = true) {
  const user = renderPanel();
  await user.selectOptions(screen.getByLabelText('Environment'), 'staging');
  await user.selectOptions(
    screen.getByLabelText('Gateway'),
    await screen.findByText(gateway.display_name)
  );
  if (autoDeploy) await user.click(screen.getByLabelText('Auto-deploy'));
  await user.click(screen.getByRole('button', { name: 'Add assignment' }));
}

describe('ApiGatewayAssignmentsPanel', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  afterEach(() => {
    server.resetHandlers();
    vi.restoreAllMocks();
  });

  it('lists assignments without editing controls when deployment is disabled', async () => {
    renderPanel(false);
    expect(await screen.findByText('edge')).toBeVisible();
    expect(screen.getByText('Staging')).toBeVisible();
    expect(screen.getByText('Enabled')).toBeVisible();
    expect(screen.queryByRole('button')).toBeNull();
    expect(screen.queryByRole('combobox')).toBeNull();
    expect(screen.queryByRole('checkbox')).toBeNull();
  });

  it.each([true, false])(
    'creates and reloads an assignment with auto-deploy %s',
    async (auto_deploy) => {
      const create = vi.spyOn(apiService, 'createApiGatewayAssignment');
      const saved = { ...assignment, auto_deploy };
      server.use(
        http.get(endpoint, empty, { once: true }),
        http.post(endpoint, () => {
          server.use(http.get(endpoint, () => HttpResponse.json({ items: [saved], total: 1 })));
          return HttpResponse.json(saved);
        })
      );
      await addAssignment(auto_deploy);
      expect(await screen.findByText(auto_deploy ? 'Enabled' : 'Disabled')).toBeVisible();
      expect(create).toHaveBeenCalledWith('acme', 'catalog-1', { ...payload, auto_deploy });
    }
  );

  it('removes the selected assignment and refreshes the list', async () => {
    const remove = vi.spyOn(apiService, 'deleteApiGatewayAssignment');
    server.use(
      http.delete(endpoint + '/a1', () => {
        server.use(http.get(endpoint, empty));
        return new HttpResponse(null, { status: 204 });
      })
    );
    const user = renderPanel();
    await user.click(await screen.findByRole('button', { name: /Remove/ }));
    expect(await screen.findByText('No gateway assignments.')).toBeVisible();
    expect(remove).toHaveBeenCalledWith('acme', 'catalog-1', 'a1');
  });

  it('shows the server detail on creation failure', async () => {
    server.use(http.post(endpoint, failure(409, 'Already assigned')));
    await addAssignment();
    expect(await screen.findByRole('alert')).toHaveTextContent('Already assigned');
  });

  it('keeps the assignment and shows the server detail on removal failure', async () => {
    server.use(http.delete(endpoint + '/a1', failure(403, 'Removal denied')));
    const user = renderPanel();
    await user.click(await screen.findByRole('button', { name: /Remove/ }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Removal denied');
    expect(screen.getByText('edge')).toBeVisible();
  });
});
