import { render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DeployAPIDialog } from '../../pages/GatewayDeployments/DeployAPIDialog';
import { apiService } from '../../services/api';
import { mockAPI, mockTenant } from '../../test/helpers';

afterEach(() => vi.restoreAllMocks());

describe('regression/CAB-2863', () => {
  it('filters deployment API options by name or version and reports no matches', async () => {
    const user = userEvent.setup();
    const tenant = mockTenant();
    const apis = [
      { name: 'card-payments', version: '1.0.0' },
      { name: 'scheduled-payments', version: '1.1.0' },
      { name: 'orders', version: '2.7.1' },
      { name: 'shipping', version: '2.7.3' },
      { name: 'inventory', version: '2.8.0' },
      { name: 'reports', version: '3.0.0' },
    ].map((api) => mockAPI({ ...api, id: api.name, tenant_id: tenant.id }));

    vi.spyOn(apiService, 'getTenants').mockResolvedValue([tenant]);
    vi.spyOn(apiService, 'getGatewayInstances').mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 100,
    });
    vi.spyOn(apiService, 'getApis').mockResolvedValue(apis);

    render(<DeployAPIDialog onClose={vi.fn()} onDeployed={vi.fn()} />);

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
});
