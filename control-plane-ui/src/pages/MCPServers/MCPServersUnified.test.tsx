import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import type { PersonaRole } from '../../test/helpers';
import { createAuthMock, mockExternalMCPServer, renderWithProviders } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';

const featureFlags = vi.hoisted(() => ({ enableMcpCatalog: true }));
const mockListConnectors = vi.fn();
const mockAuthorize = vi.fn();
const mockDisconnect = vi.fn();
const mockPromote = vi.fn();
const mockListServers = vi.fn();
const mockTestConnection = vi.fn();
const mockSyncTools = vi.fn();
const mockDeleteServer = vi.fn();
const mockCreateServer = vi.fn();

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({
    activeEnvironment: 'dev',
    activeConfig: { name: 'dev', label: 'Development', mode: 'full', color: 'green' },
    environments: [],
    endpoints: null,
    switchEnvironment: vi.fn(),
    loading: false,
    error: null,
  }),
}));

vi.mock('../../config', () => ({
  config: {
    features: featureFlags,
  },
}));

vi.mock('../../services/mcpConnectorsApi', () => ({
  mcpConnectorsService: {
    listConnectors: (...args: unknown[]) => mockListConnectors(...args),
    authorize: (...args: unknown[]) => mockAuthorize(...args),
    disconnect: (...args: unknown[]) => mockDisconnect(...args),
    promote: (...args: unknown[]) => mockPromote(...args),
  },
}));

vi.mock('../../services/externalMcpServersApi', () => ({
  externalMcpServersService: {
    listServers: (...args: unknown[]) => mockListServers(...args),
    testConnection: (...args: unknown[]) => mockTestConnection(...args),
    syncTools: (...args: unknown[]) => mockSyncTools(...args),
    deleteServer: (...args: unknown[]) => mockDeleteServer(...args),
    createServer: (...args: unknown[]) => mockCreateServer(...args),
  },
}));

const mockToast = { success: vi.fn(), error: vi.fn(), info: vi.fn() };
vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => mockToast,
}));

const mockConfirm = vi.fn().mockResolvedValue(false);
vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [mockConfirm, null],
}));

vi.mock('@stoa/shared/components/EmptyState', () => ({
  EmptyState: ({ title }: { title?: string }) => <div data-testid="empty-state">{title}</div>,
}));

vi.mock('@stoa/shared/components/Skeleton', () => ({
  CardSkeleton: () => <div data-testid="card-skeleton" />,
}));

vi.mock('../ExternalMCPServers/ExternalMCPServerModal', () => ({
  ExternalMCPServerModal: ({ onClose }: { onClose: () => void }) => (
    <div data-testid="server-modal">
      <button onClick={onClose}>Close</button>
    </div>
  ),
}));

import { MCPServersUnified } from './MCPServersUnified';

const mockConnectors = [
  {
    id: '1',
    slug: 'linear',
    display_name: 'Linear',
    description: 'Project management for modern teams',
    icon_url: 'https://example.com/linear.png',
    category: 'project_management',
    mcp_base_url: 'https://mcp.linear.app',
    transport: 'sse',
    oauth_scopes: 'read write',
    oauth_pkce_required: true,
    documentation_url: 'https://linear.app/docs',
    is_featured: true,
    enabled: true,
    sort_order: 1,
    is_connected: true,
    connected_server_id: 'srv-1',
    connection_health: 'healthy',
    connected_environment: 'dev',
  },
  {
    id: '2',
    slug: 'github',
    display_name: 'GitHub',
    description: 'Code hosting and collaboration',
    icon_url: null,
    category: 'development',
    mcp_base_url: 'https://mcp.github.com',
    transport: 'streamable_http',
    oauth_scopes: 'repo',
    oauth_pkce_required: false,
    documentation_url: null,
    is_featured: false,
    enabled: true,
    sort_order: 2,
    is_connected: false,
    connected_server_id: null,
    connection_health: null,
  },
];

const mockServers = [
  {
    id: 'srv-1',
    name: 'my-linear',
    display_name: 'My Linear',
    transport: 'sse',
    url: 'https://mcp.linear.app',
    auth_type: 'oauth2',
    icon: null,
    enabled: true,
    health_status: 'healthy' as const,
    tools_count: 12,
    tool_prefix: 'linear',
    sync_error: null,
    gateway_instance_id: 'gw-inst-abc123',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
  },
  {
    id: 'srv-2',
    name: 'custom-api',
    display_name: 'Custom API',
    transport: 'http',
    url: 'https://mcp.example.com',
    auth_type: 'api_key',
    icon: null,
    enabled: true,
    health_status: 'unknown' as const,
    tools_count: 0,
    tool_prefix: null,
    sync_error: null,
    created_at: '2026-01-02T00:00:00Z',
    updated_at: '2026-01-02T00:00:00Z',
  },
];

const platformServer = mockExternalMCPServer({
  id: 'srv-platform',
  name: 'platform-tools',
  display_name: 'Platform Tools',
  is_platform: true,
});
const platformListing = {
  servers: [platformServer, ...mockServers],
  total_count: mockServers.length + 1,
};

function renderComponent(route = '/mcp-servers') {
  return renderWithProviders(<MCPServersUnified />, { route });
}

describe('MCPServersUnified', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockListConnectors.mockResolvedValue({
      connectors: mockConnectors,
      total_count: mockConnectors.length,
    });
    mockListServers.mockResolvedValue({
      servers: mockServers,
      total_count: mockServers.length,
    });
  });

  it('renders the page header and all three tabs with Catalog enabled', async () => {
    renderComponent();
    await screen.findByTestId('empty-state');
    expect(screen.getByRole('heading', { name: 'MCP Servers' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Platform' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Catalog' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Custom Servers' })).toBeInTheDocument();
  });

  it('defaults to Platform and lists only platform servers', async () => {
    mockListServers.mockResolvedValueOnce(platformListing);
    renderComponent();

    expect(await screen.findByRole('heading', { name: 'Platform Tools' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'My Linear' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Custom API' })).not.toBeInTheDocument();
    expect(mockListConnectors).not.toHaveBeenCalled();
  });

  it('lists platform servers when ?tab=platform', async () => {
    mockListServers.mockResolvedValueOnce(platformListing);
    renderComponent('/mcp-servers?tab=platform');

    expect(await screen.findByRole('heading', { name: 'Platform Tools' })).toBeInTheDocument();
  });

  it('falls back to Platform for an unknown tab', async () => {
    mockListServers.mockResolvedValueOnce(platformListing);
    renderComponent('/mcp-servers?tab=unknown');

    expect(await screen.findByRole('heading', { name: 'Platform Tools' })).toBeInTheDocument();
  });

  it('calls syncTools for a platform server when Sync Tools is clicked', async () => {
    mockListServers.mockResolvedValue(platformListing);
    mockSyncTools.mockResolvedValueOnce({ synced_count: 0, removed_count: 0, tools: [] });
    renderComponent('/mcp-servers?tab=platform');

    const syncButton = await screen.findByRole('button', { name: 'Sync Tools' });
    await act(async () => {
      fireEvent.click(syncButton);
    });

    expect(mockSyncTools).toHaveBeenCalledExactlyOnceWith(platformServer.id);
  });

  it('hides Catalog and still defaults to Platform when the catalog flag is off', async ({
    onTestFinished,
  }) => {
    featureFlags.enableMcpCatalog = false;
    // The feature flag is read when the page module is evaluated.
    vi.resetModules();
    onTestFinished(() => {
      featureFlags.enableMcpCatalog = true;
      vi.resetModules();
    });

    const { MCPServersUnified: MCPServersWithoutCatalog } = await import('./MCPServersUnified');
    mockListServers.mockResolvedValueOnce(platformListing);
    renderWithProviders(<MCPServersWithoutCatalog />, { route: '/mcp-servers' });

    expect(await screen.findByRole('heading', { name: 'Platform Tools' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Catalog' })).not.toBeInTheDocument();
  });

  it('renders connector cards after switching to Catalog', async () => {
    renderComponent();

    fireEvent.click(screen.getByRole('button', { name: 'Catalog' }));

    expect(await screen.findByRole('heading', { name: 'GitHub' })).toBeInTheDocument();
    expect(screen.getAllByRole('heading', { name: 'Linear' })[0]).toBeInTheDocument();
  });

  it('opens Custom Servers tab when ?tab=custom', async () => {
    renderComponent('/mcp-servers?tab=custom');
    await waitFor(() => {
      expect(screen.getByText('My Linear')).toBeInTheDocument();
    });
    expect(screen.getByText('Custom API')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Platform' })).toBeInTheDocument();
  });

  it('switches from Platform to Custom Servers on click', async () => {
    mockListServers.mockResolvedValueOnce(platformListing);
    renderComponent();
    await screen.findByRole('heading', { name: 'Platform Tools' });

    fireEvent.click(screen.getByRole('button', { name: 'Custom Servers' }));

    expect(await screen.findByRole('heading', { name: 'My Linear' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Custom API' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Platform Tools' })).not.toBeInTheDocument();
  });

  it('shows Add Server only on Custom Servers', async () => {
    mockListServers.mockResolvedValueOnce(platformListing);
    renderComponent();
    await screen.findByRole('heading', { name: 'Platform Tools' });
    expect(screen.queryByRole('button', { name: 'Add Server' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Catalog' }));
    await screen.findByRole('heading', { name: 'GitHub' });
    expect(screen.queryByRole('button', { name: 'Add Server' })).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Custom Servers' }));
    expect(await screen.findByRole('button', { name: 'Add Server' })).toBeInTheDocument();
  });

  it('filters Catalog cards by category', async () => {
    renderComponent('/mcp-servers?tab=catalog');
    await screen.findAllByRole('heading', { name: 'Linear' });
    expect(screen.getByRole('button', { name: 'Platform' })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: 'Development' }));

    expect(screen.getByRole('heading', { name: 'GitHub' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Linear' })).not.toBeInTheDocument();
  });

  it('calls authorize and redirects on Connect click', async ({ onTestFinished }) => {
    const redirectAfter = window.location.href;
    const authorizeUrl = new URL('#connector-authorize', redirectAfter).href;
    mockAuthorize.mockResolvedValueOnce({ authorize_url: authorizeUrl, state: 'xyz' });
    onTestFinished(() => window.history.replaceState(null, '', redirectAfter));

    renderComponent('/mcp-servers?tab=catalog');
    const connectButton = await screen.findByRole('button', { name: 'Connect' });
    await act(async () => {
      fireEvent.click(connectButton);
    });

    expect(mockAuthorize).toHaveBeenCalledWith('github', { redirect_after: redirectAfter });
    expect(window.location.href).toBe(authorizeUrl);
  });

  it('Test button calls testConnection on Custom tab', async () => {
    mockTestConnection.mockResolvedValue({
      success: true,
      tools_discovered: 12,
      latency_ms: 42,
    });

    renderComponent('/mcp-servers?tab=custom');
    await waitFor(() => {
      expect(screen.getByText('My Linear')).toBeInTheDocument();
    });

    const testButtons = screen.getAllByText('Test');
    fireEvent.click(testButtons[0]);

    await waitFor(() => {
      expect(mockTestConnection).toHaveBeenCalledWith('srv-1');
    });
  });

  it('shows error state on Catalog tab', async () => {
    mockListConnectors.mockRejectedValue(new Error('Network error'));
    renderComponent('/mcp-servers?tab=catalog');
    expect(await screen.findByText('Network error')).toBeInTheDocument();
  });

  it('shows error state on Custom Servers tab', async () => {
    mockListServers.mockRejectedValue(new Error('Server error'));
    renderComponent('/mcp-servers?tab=custom');
    await waitFor(() => {
      expect(screen.getByText('Server error')).toBeInTheDocument();
    });
  });

  it('shows empty state when no custom servers', async () => {
    mockListServers.mockResolvedValue({ servers: [], total_count: 0 });
    renderComponent('/mcp-servers?tab=custom');
    await waitFor(() => {
      expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    });
  });

  it('shows the environment badge on the connected connector card', async () => {
    renderComponent('/mcp-servers?tab=catalog');

    fireEvent.click(await screen.findByRole('button', { name: 'Project Management' }));

    expect(screen.getByText('Development', { selector: 'span' })).toBeInTheDocument();
  });

  it('shows promote button for connected dev connectors', async () => {
    renderComponent('/mcp-servers?tab=catalog');
    const [promoteButton] = await screen.findAllByTitle('Promote to Staging');
    expect(promoteButton).toBeEnabled();
  });

  it('calls promote API on promote click', async () => {
    mockPromote.mockResolvedValueOnce({
      slug: 'linear',
      source_environment: 'dev',
      target_environment: 'staging',
      server_id: 'srv-2',
      server_name: 'linear-staging',
      credentials_cloned: true,
    });

    renderComponent('/mcp-servers?tab=catalog');
    const [promoteButton] = await screen.findAllByTitle('Promote to Staging');
    await act(async () => {
      fireEvent.click(promoteButton);
    });

    expect(mockPromote).toHaveBeenCalledWith('linear', {
      target_environment: 'staging',
      confirm: false,
    });
  });

  it('defaults the Catalog environment filter to all environments', async () => {
    renderComponent('/mcp-servers?tab=catalog');
    const environmentFilter = await screen.findByRole('combobox', { name: 'Environment' });
    expect(environmentFilter).toHaveDisplayValue('All environments');
  });

  it('passes environment filter to API', async () => {
    renderComponent('/mcp-servers?tab=catalog');
    const environmentFilter = await screen.findByRole('combobox', { name: 'Environment' });

    fireEvent.change(environmentFilter, { target: { value: 'staging' } });

    expect(await screen.findByRole('combobox', { name: 'Environment' })).toHaveValue('staging');
    expect(mockListConnectors).toHaveBeenLastCalledWith(undefined, 'staging');
  });

  it('shows gateway instance ID for bound servers', async () => {
    renderComponent('/mcp-servers?tab=custom');
    await waitFor(() => {
      expect(screen.getByText('My Linear')).toBeInTheDocument();
    });
    expect(screen.getByText('gw-inst-abc123')).toBeInTheDocument();
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the page without crashing', async () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        renderComponent();
        await waitFor(() => {
          expect(screen.getByText('MCP Servers')).toBeInTheDocument();
        });
      });
    }
  );
});
