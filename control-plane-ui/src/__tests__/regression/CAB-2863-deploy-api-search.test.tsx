import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DeployAPIDialog } from '../../pages/GatewayDeployments/DeployAPIDialog';
import { apiService } from '../../services/api';
import { mockAPI, mockTenant } from '../../test/helpers';

afterEach(() => vi.restoreAllMocks());

describe('regression/CAB-2863', () => {
  const tenantB = mockTenant({ id: 'tenant-b', name: 'Tenant B' });

  function renderDialog() {
    const tenant = mockTenant();
    const apis = [
      { name: 'card-payments', version: '1.0.0' },
      { name: 'scheduled-payments', version: '1.1.0' },
      { name: 'orders', version: '2.7.1' },
      { name: 'shipping', version: '2.7.3' },
      { name: 'inventory', version: '2.8.0' },
      { name: 'reports', version: '3.0.0' },
    ].map((api) => mockAPI({ ...api, id: api.name, tenant_id: tenant.id }));

    const apisB = ['billing', 'catalog'].map((name) =>
      mockAPI({ id: name, name, tenant_id: tenantB.id })
    );
    vi.spyOn(apiService, 'getTenants').mockResolvedValue([tenant, tenantB]);
    vi.spyOn(apiService, 'getGatewayInstances').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 100,
    });
    vi.spyOn(apiService, 'getApis').mockImplementation(async (id) =>
      id === tenant.id ? apis : apisB
    );

    render(<DeployAPIDialog onClose={vi.fn()} onDeployed={vi.fn()} />);
  }

  it('filters deployment API options by name or version and reports no matches', async () => {
    const user = userEvent.setup();
    renderDialog();

    const search = await screen.findByRole('textbox', { name: 'Search APIs' });
    const apiSelect = within(screen.getByLabelText('API'));
    const optionLabels = () => apiSelect.getAllByRole('option').map((option) => option.textContent);
    expect(apiSelect.getAllByRole('option')).toHaveLength(6);

    await user.type(search, 'PAY');
    expect(optionLabels()).toEqual([
      'Select an API...',
      'card-payments v1.0.0',
      'scheduled-payments v1.1.0',
    ]);

    await user.clear(search);
    await user.type(search, '.7');
    expect(optionLabels()).toEqual(['Select an API...', 'orders v2.7.1', 'shipping v2.7.3']);

    await user.clear(search);
    await user.type(search, 'zzz');
    expect(optionLabels()).toEqual(['Select an API...']);
    expect(screen.getByText('No APIs match "zzz"')).toBeVisible();
  });

  it('clears API search when switching tenants', async () => {
    const user = userEvent.setup();
    renderDialog();

    await user.type(await screen.findByRole('textbox', { name: 'Search APIs' }), 'orders');
    await user.selectOptions(screen.getByLabelText('Tenant'), tenantB.id);

    expect(await screen.findByRole('option', { name: /billing/ })).toBeVisible();
    expect(screen.getByRole('option', { name: /catalog/ })).toBeVisible();
  });
});
