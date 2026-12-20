import { fireEvent, render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { DeployAPIDialog } from '../../pages/GatewayDeployments/DeployAPIDialog';
import { apiService } from '../../services/api';
import { mockAPI, mockGatewayInstance, mockTenant } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('regression/CAB-2954', () => {
  const reason = 'The target gateway is <strong>disabled</strong>';

  it.each([
    { data: { detail: reason }, message: reason },
    { data: {}, message: 'Failed to deploy API' },
  ])('shows "$message" and keeps the selected deployment target', async ({ data, message }) => {
    const tenant = mockTenant();
    const api = mockAPI({ tenant_id: tenant.id });
    const gateway = mockGatewayInstance();
    const deployUrl = `${config.api.baseUrl}/v1/tenants/${tenant.id}/apis/${api.name}/deploy`;
    const rejectDeploy = vi.fn(() => HttpResponse.json(data, { status: 409 }));
    server.use(http.post(deployUrl, rejectDeploy));

    vi.spyOn(apiService, 'getTenants').mockResolvedValue([tenant]);
    vi.spyOn(apiService, 'getApis').mockResolvedValue([api]);
    vi.spyOn(apiService, 'getGatewayInstances').mockResolvedValue({
      items: [gateway],
      total: 1,
      page: 1,
      page_size: 100,
    });
    vi.spyOn(apiService, 'getDeployableEnvironments').mockResolvedValue({
      environments: [{ environment: 'dev', deployable: true, promotion_status: 'not_required' }],
    });
    vi.spyOn(apiService, 'getGatewayDeployments').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 100,
    });

    const onClose = vi.fn();
    const onDeployed = vi.fn();
    render(<DeployAPIDialog onClose={onClose} onDeployed={onDeployed} />);

    await screen.findByRole('option', { name: `${api.name} v${api.version}` });
    fireEvent.change(screen.getByLabelText('API'), { target: { value: api.name } });
    const target = await screen.findByRole('checkbox', { name: /STOA Edge MCP Gateway/ });
    fireEvent.click(target);
    fireEvent.click(screen.getByRole('button', { name: 'Deploy to 1 gateway' }));

    expect(await screen.findByText(message)).toBeVisible();
    expect(rejectDeploy).toHaveBeenCalledTimes(1);
    expect(screen.getByRole('dialog')).toBeVisible();
    expect(screen.getByLabelText('API')).toHaveValue(api.name);
    expect(screen.getByLabelText('Environment')).toHaveValue('dev');
    expect(target).toBeChecked();
    expect(screen.getByRole('button', { name: 'Deploy to 1 gateway' })).toBeEnabled();
    expect(onClose).not.toHaveBeenCalled();
    expect(onDeployed).not.toHaveBeenCalled();
  });
});
