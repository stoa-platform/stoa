import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor, fireEvent, within } from '@testing-library/react';
import { ToolPermissionsMatrix } from './ToolPermissionsMatrix';
import { createAuthMock, renderWithProviders } from '../test/helpers';
import { useAuth } from '../contexts/AuthContext';
import { apiService } from '../services/api';
import { externalMcpServersService } from '../services/externalMcpServersApi';
import type { PersonaRole } from '../test/helpers';

vi.mock('../contexts/AuthContext', () => ({ useAuth: vi.fn() }));
vi.mock('../services/api', () => ({
  apiService: {
    listToolPermissions: vi.fn(),
    upsertToolPermission: vi.fn(),
    deleteToolPermission: vi.fn(),
  },
}));
vi.mock('../services/externalMcpServersApi', () => ({
  externalMcpServersService: {
    listServers: vi.fn(),
    getServer: vi.fn(),
  },
}));

const mockServersResponse = {
  servers: [
    {
      id: 'srv-1',
      name: 'linear-mcp',
      display_name: 'Linear',
      base_url: 'https://mcp.linear.app',
      transport: 'sse' as const,
      auth_type: 'bearer_token' as const,
      enabled: true,
      health_status: 'healthy' as const,
      tools_count: 2,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  total_count: 1,
  page: 1,
  page_size: 100,
};

const mockServerDetail = {
  ...mockServersResponse.servers[0],
  tools: [
    {
      id: 't1',
      name: 'linear_create_issue',
      namespaced_name: 'linear_create_issue',
      description: 'Create a Linear issue',
      enabled: true,
      synced_at: '2026-01-01T00:00:00Z',
    },
    {
      id: 't2',
      name: 'linear_list_issues',
      namespaced_name: 'linear_list_issues',
      description: 'List Linear issues',
      enabled: true,
      synced_at: '2026-01-01T00:00:00Z',
    },
  ],
};

const mockPermissions = {
  items: [
    {
      id: 'perm-1',
      tenant_id: 'test-tenant',
      mcp_server_id: 'srv-1',
      tool_name: 'linear_create_issue',
      allowed: false,
      created_by: 'user-1',
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    },
  ],
  total: 1,
  page: 1,
  page_size: 100,
};

const firstPage = {
  ...mockPermissions,
  items: Array.from({ length: 100 }, (_, i) => ({
    ...mockPermissions.items[0],
    id: `perm-${i}`,
    tool_name: i === 0 ? 'linear_list_issues' : `other_tool_${i}`,
    allowed: true,
  })),
  total: 101,
};

function toolRow(name: string) {
  return within(screen.getByRole('group', { name }));
}

describe('ToolPermissionsMatrix', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.setItem('stoa-active-tenant', 'test-tenant');
    vi.mocked(externalMcpServersService.listServers).mockResolvedValue(mockServersResponse);
    vi.mocked(externalMcpServersService.getServer).mockResolvedValue(mockServerDetail);
    vi.mocked(apiService.listToolPermissions).mockResolvedValue(mockPermissions);
    vi.mocked(apiService.upsertToolPermission).mockResolvedValue(mockPermissions.items[0]);
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin'])('%s can edit', (role) => {
    beforeEach(() => {
      vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
    });

    it('renders page title', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      expect(screen.getByText('Tool Permissions')).toBeInTheDocument();
    });

    it('loads servers and tools', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      await waitFor(() => expect(screen.getByText('Linear')).toBeInTheDocument());
    });

    it('shows tool permissions when server is expanded', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      await waitFor(() => expect(screen.getByText('Linear')).toBeInTheDocument());

      // Expand the server
      fireEvent.click(screen.getByText('Linear'));

      await waitFor(() => {
        expect(screen.getByText('linear_create_issue')).toBeInTheDocument();
        expect(screen.getByText('linear_list_issues')).toBeInTheDocument();
      });
    });

    it('shows both explicit denials and missing permissions as denied', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      fireEvent.click(await screen.findByText('Linear'));

      expect(screen.getByText(/Tools are denied by default/)).toBeInTheDocument();
      expect(screen.getAllByRole('button', { name: 'Denied' })).toHaveLength(2);
      expect(screen.getByRole('button', { name: 'Deny all' })).toBeDisabled();
    });

    it('shows save and reset buttons', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      await waitFor(() => expect(screen.getByText('Linear')).toBeInTheDocument());
      expect(screen.getByText('Save Changes')).toBeInTheDocument();
      expect(screen.getByText('Reset')).toBeInTheDocument();
    });

    it('allows a missing tool on toggle and restores the default on reset', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      fireEvent.click(await screen.findByText('Linear'));
      const tool = toolRow('linear_list_issues');
      fireEvent.click(tool.getByRole('button', { name: 'Denied' }));

      expect(tool.getByRole('button', { name: 'Allowed' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Save Changes' })).toBeEnabled();
      fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
      expect(tool.getByRole('button', { name: 'Denied' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Save Changes' })).toBeDisabled();
    });

    it('saves an explicit allow for a previously missing rule', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      fireEvent.click(await screen.findByText('Linear'));
      fireEvent.click(toolRow('linear_list_issues').getByRole('button', { name: 'Denied' }));
      fireEvent.click(screen.getByText('Save Changes'));

      await waitFor(() =>
        expect(apiService.upsertToolPermission).toHaveBeenCalledWith('test-tenant', {
          mcp_server_id: 'srv-1',
          tool_name: 'linear_list_issues',
          allowed: true,
        })
      );
    });

    it('shows bulk Allow all / Deny all buttons per server', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      await waitFor(() => expect(screen.getByText('Linear')).toBeInTheDocument());
      expect(screen.getByText('Allow all')).toBeInTheDocument();
      expect(screen.getByText('Deny all')).toBeInTheDocument();
    });
  });

  describe.each<PersonaRole>(['devops', 'viewer'])('%s cannot edit', (role) => {
    beforeEach(() => {
      vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
    });

    it('renders page in read-only mode', async () => {
      renderWithProviders(<ToolPermissionsMatrix />);
      expect(screen.getByText('Tool Permissions')).toBeInTheDocument();
      // No save/reset buttons for read-only users
      expect(screen.queryByText('Save Changes')).not.toBeInTheDocument();
    });
  });

  it('shows an explicit allow beyond the first 100 permissions', async () => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('tenant-admin'));
    vi.mocked(apiService.listToolPermissions)
      .mockResolvedValueOnce(firstPage)
      .mockResolvedValueOnce({
        ...firstPage,
        page: 2,
        items: [{ ...mockPermissions.items[0], id: 'perm-100', allowed: true }],
      });

    renderWithProviders(<ToolPermissionsMatrix />);
    fireEvent.click(await screen.findByText('Linear'));
    expect(apiService.listToolPermissions).toHaveBeenCalledTimes(2);
    expect(apiService.listToolPermissions).toHaveBeenLastCalledWith('test-tenant', {
      page: 2,
      page_size: 100,
    });
    expect(toolRow('linear_create_issue').getByText('Allowed')).toBeInTheDocument();
    expect(toolRow('linear_list_issues').getByText('Allowed')).toBeInTheDocument();
  });

  it.each([
    ['a zero page size', { page_size: 0 }],
    ['a negative page size', { page_size: -1 }],
    ['a fractional page size', { page_size: 1.5 }],
    ['a negative total', { total: -1 }],
    ['a fractional total', { total: 1.5 }],
    ['an infinite total', { total: Infinity }],
    ['the wrong page number', { page: 2 }],
  ])('stops after the first page with %s', async (_, metadata) => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('tenant-admin'));
    vi.mocked(apiService.listToolPermissions).mockResolvedValueOnce({ ...firstPage, ...metadata });

    renderWithProviders(<ToolPermissionsMatrix />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load tool permissions');
    expect(screen.queryByText('Linear')).not.toBeInTheDocument();
    expect(apiService.listToolPermissions).toHaveBeenCalledTimes(1);
  });

  it.each([
    ['a growing total', { total: 201 }],
    ['a shrinking total', { total: 100, items: [firstPage.items[0]] }],
    ['a zero page size', { page_size: 0 }],
    ['a negative page size', { page_size: -1 }],
    ['a changed page size', { page_size: 99 }],
    ['a repeated page number', { page: 1 }],
    ['an overlapping permission', { items: [firstPage.items[0]] }],
  ])('stops after the second page with %s', async (_, changes) => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('tenant-admin'));
    vi.mocked(apiService.listToolPermissions)
      .mockResolvedValueOnce(firstPage)
      .mockResolvedValueOnce({ ...firstPage, page: 2, items: mockPermissions.items, ...changes });

    renderWithProviders(<ToolPermissionsMatrix />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load tool permissions');
    expect(screen.queryByText('Linear')).not.toBeInTheDocument();
    expect(apiService.listToolPermissions).toHaveBeenCalledTimes(2);
  });

  it('hides the matrix if a later permission page fails', async () => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('tenant-admin'));
    vi.mocked(apiService.listToolPermissions)
      .mockResolvedValueOnce(firstPage)
      .mockRejectedValueOnce(new Error('Page unavailable'));

    renderWithProviders(<ToolPermissionsMatrix />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load tool permissions');
    expect(screen.queryByText('Linear')).not.toBeInTheDocument();
  });

  it('shows no-tenant message when no tenant selected', () => {
    localStorage.removeItem('stoa-active-tenant');
    const mock = createAuthMock('cpi-admin');
    vi.mocked(useAuth).mockReturnValue({
      ...mock,
      user: { ...mock.user, tenant_id: undefined },
    });
    renderWithProviders(<ToolPermissionsMatrix />);
    expect(screen.getByText(/No tenant selected/i)).toBeInTheDocument();
  });

  it('shows empty state when no servers have tools', async () => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(externalMcpServersService.listServers).mockResolvedValue({
      servers: [],
      total_count: 0,
      page: 1,
      page_size: 100,
    });
    vi.mocked(apiService.listToolPermissions).mockResolvedValue({
      items: [],
      total: 0,
      page: 1,
      page_size: 100,
    });

    renderWithProviders(<ToolPermissionsMatrix />);
    await waitFor(() =>
      expect(screen.getByText(/No MCP servers with tools found/i)).toBeInTheDocument()
    );
  });
});
