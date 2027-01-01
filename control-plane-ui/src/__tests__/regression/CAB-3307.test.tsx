import { beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { Route, Routes } from 'react-router-dom';
import { createAuthMock, mockGatewayInstance, renderWithProviders } from '../../test/helpers';
import * as auth from '../../contexts/AuthContext';
import { GatewayDetail } from '../../pages/Gateways/GatewayDetail';
import { GatewayList } from '../../pages/Gateways/GatewayList';
import { GatewayRegistrationForm } from '../../pages/Gateways/GatewayRegistrationForm';

const [create, list, detail] = vi.hoisted(() => [vi.fn(), vi.fn(), vi.fn()]);
vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev' }),
}));
vi.mock('@stoa/shared/components/Toast', () => ({ useToastActions: () => ({}) }));
vi.mock('@stoa/shared/components/ConfirmDialog', () => ({ useConfirm: () => [vi.fn(), null] }));
vi.mock('../../services/api', () => ({
  apiService: {
    getGatewayInstances: list,
    getGatewayInstance: detail,
    createGatewayInstance: create,
    getGatewayOverview: async () => null,
    getGatewayDeployments: async () => ({ items: [] }),
    getGatewayTools: async () => [],
  },
}));

const connect = {
  gateway_type: 'stoa',
  target_gateway_type: 'envoy',
  deployment_mode: 'connect',
  topology: 'remote-agent',
} as const;
const gw = mockGatewayInstance({
  ...connect,
  name: 'link-envoy',
  mode: 'connect',
  auth_config: { private: 'private-value' },
});
beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
});

describe.each(['list', 'detail'])('CAB-3307 %s', (view) => {
  function show(row: object) {
    list.mockResolvedValue({ items: [row], total: 1 });
    detail.mockResolvedValue(row);
    if (view === 'list') return renderWithProviders(<GatewayList />);
    return renderWithProviders(
      <Routes>
        <Route path="/gateways/:id" element={<GatewayDetail />} />
      </Routes>,
      { route: '/gateways/' + gw.id }
    );
  }
  it('updates from ACK to NACK without disclosing diagnostics or treating the rejected version as active', async () => {
    const { queryClient } = show({ ...gw, xds_sync: { status: 'acked', current_version: '0' } });
    expect(await screen.findByText('Envoy')).toBeInTheDocument();
    expect(screen.getByText('xDS ACK · Confirmed: 0')).toBeInTheDocument();
    const next = {
      ...gw,
      xds_sync: {
        status: 'nacked',
        current_version: 'v2',
        last_nack_version: 'rejected-v3',
        last_nack_reason: 'private-reason',
      },
    };
    if (view === 'list') queryClient.setQueryData(['gateways', false], { items: [next], total: 1 });
    else queryClient.setQueryData(['gateway', gw.id], next);
    expect(await screen.findByText('xDS NACK · Confirmed: v2')).toBeInTheDocument();
    expect(document.body.innerHTML).not.toMatch(/rejected-v3|private-reason|private-value/);
  });
  it.each([
    [undefined, 'Unknown'],
    [null, 'Unknown'],
    [{ status: 'other' }, 'Unknown'],
    [{ status: 'nacked', current_version: '  ' }, 'NACK'],
    [{ status: 'pending', current_version: null }, 'Pending'],
  ] as const)('handles %j safely', async (xds_sync, status) => {
    show({ ...gw, xds_sync });
    await screen.findByText('xDS ' + status + ' · Confirmed: Unavailable');
  });
  it.each(['kong', 'ENVOY', undefined])(
    'ignores xDS on %s even with envoy in name',
    async (target_gateway_type) => {
      show({ ...gw, target_gateway_type, xds_sync: { status: 'acked', current_version: 'v1' } });
      await screen.findByText(gw.display_name);
      expect(screen.queryByText(/^xDS /)).not.toBeInTheDocument();
      expect(screen.queryByText('Envoy')).not.toBeInTheDocument();
    }
  );
});

function change(name: string, value: string) {
  fireEvent.change(document.querySelector('[name="' + name + '"]')!, { target: { value } });
}
function register(onCreated = vi.fn()) {
  renderWithProviders(<GatewayRegistrationForm onCreated={onCreated} onCancel={vi.fn()} />);
  change('name', 'link');
  change('display_name', 'Remote');
  change('base_url', gw.base_url);
  change('gateway_type', 'envoy');
  return () => fireEvent.submit(document.querySelector('form')!);
}
it('posts a Connect target, hides server errors and clears specific fields when switching', async () => {
  create.mockRejectedValueOnce(new Error('private-error'));
  const created = vi.fn();
  const submit = register(created);
  change('target_gateway_url', 'https://target.example.org');
  submit();
  expect(await screen.findByRole('alert')).not.toHaveTextContent('private-error');
  expect(create).toHaveBeenCalledWith(
    expect.objectContaining({ ...connect, target_gateway_url: 'https://target.example.org' })
  );
  change('gateway_type', 'webmethods');
  submit();
  await waitFor(() => expect(created).toHaveBeenCalledOnce());
  const other = create.mock.calls[1][0];
  expect(other.gateway_type).toBe('webmethods');
  for (const key of ['target_gateway_url', 'target_gateway_type', 'topology', 'deployment_mode'])
    expect(other).not.toHaveProperty(key);
});
it.each([
  ['name', '  '],
  ['base_url', 'https://:@example.org'],
  ['display_name', 'x'.repeat(256)],
  ['tenant_id', 'x'.repeat(256)],
  ['target_gateway_url', 'ftp://example.org'],
  ['base_url', 'https://user@example.org'],
  ['base_url', 'https://example.org/a b'],
  ['base_url', 'https://example.org/' + 'x'.repeat(481)],
])('blocks invalid %s before POST', (name, value) => {
  const submit = register();
  change(name, value);
  submit();
  expect(screen.getByRole('alert')).toBeVisible();
  expect(create).not.toHaveBeenCalled();
});

it('registers via HTTP without sending blank optional values', async () => {
  const created = vi.fn();
  const submit = register(created);
  change('name', ' link ');
  change('tenant_id', '  ');
  change('target_gateway_url', '  ');
  const base_url = 'http://agent.example.org?tag=a@b';
  change('base_url', base_url);
  submit();
  await waitFor(() => expect(created).toHaveBeenCalledOnce());
  const [payload] = create.mock.calls[0];
  expect(payload).toMatchObject({ name: 'link', tenant_id: undefined, base_url });
  expect(payload).not.toHaveProperty('target_gateway_url');
});
