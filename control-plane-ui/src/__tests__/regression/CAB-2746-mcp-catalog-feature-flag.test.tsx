// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { describe, expect, it, vi } from 'vitest';
import { useAuth } from '@/contexts/AuthContext';
import { MCPServersUnified } from '@/pages/MCPServers/MCPServersUnified';
import { mcpConnectorsService } from '@/services/mcpConnectorsApi';
import { createAuthMock, renderWithProviders } from '@/test/helpers';

vi.mock(import('@/config'), async (importOriginal) => {
  const actual = await importOriginal();
  return {
    ...actual,
    config: {
      ...actual.config,
      features: { ...actual.config.features, enableMcpCatalog: false },
    },
  };
});

vi.mock('@/contexts/AuthContext', () => ({ useAuth: vi.fn() }));

vi.mock('@/services/mcpConnectorsApi', () => ({
  mcpConnectorsService: {
    listConnectors: vi.fn().mockResolvedValue({ connectors: [], total_count: 0 }),
  },
}));

describe('regression/CAB-2746', () => {
  it('keeps Catalog disabled when opened through a direct link', () => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));

    renderWithProviders(
      <ToastProvider>
        <MCPServersUnified />
      </ToastProvider>,
      { route: '/mcp-servers?tab=catalog' }
    );

    expect(screen.getByRole('heading', { name: 'MCP Servers' })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Catalog' })).not.toBeInTheDocument();
    expect(mcpConnectorsService.listConnectors).not.toHaveBeenCalled();
  });
});
