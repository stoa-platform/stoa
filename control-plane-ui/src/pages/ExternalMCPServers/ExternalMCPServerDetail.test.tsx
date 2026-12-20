// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { externalMcpServersService } from '../../services/externalMcpServersApi';
import { createAuthMock, mockExternalMCPServer } from '../../test/helpers';
import { ExternalMCPServerDetail } from './ExternalMCPServerDetail';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));
vi.mock('../../services/externalMcpServersApi', () => ({
  externalMcpServersService: { getServer: vi.fn() },
}));
vi.mock('@stoa/shared/components/Toast', () => ({ useToastActions: () => ({}) }));
vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [vi.fn(), null],
}));

function renderDetail(baseUrl: string) {
  vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
  vi.mocked(externalMcpServersService.getServer).mockResolvedValue({
    ...mockExternalMCPServer({ base_url: baseUrl, has_credentials: true, tools_count: 0 }),
    tools: [],
  });

  render(
    <MemoryRouter initialEntries={['/external-mcp-servers/srv-1']}>
      <Routes>
        <Route path="/external-mcp-servers/:id" element={<ExternalMCPServerDetail />} />
      </Routes>
    </MemoryRouter>
  );
}

describe('ExternalMCPServerDetail', () => {
  it('displays masked credentials and renders the redacted URL as text', async () => {
    const maskedUrl = 'https://********@mcp.example.test/********?********';
    renderDetail(maskedUrl);

    expect(await screen.findByText(maskedUrl)).toBeVisible();
    expect(screen.getByText('Credentials ********')).toBeVisible();
    expect(screen.queryByRole('link', { name: maskedUrl })).not.toBeInTheDocument();
  });

  it('keeps a standard MCP endpoint clickable', async () => {
    const baseUrl = 'https://mcp.example.test/sse';
    renderDetail(baseUrl);

    expect(await screen.findByRole('link', { name: baseUrl })).toHaveAttribute('href', baseUrl);
  });
});
