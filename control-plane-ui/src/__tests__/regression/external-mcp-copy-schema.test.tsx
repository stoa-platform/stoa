// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { ExternalMCPServerDetail } from '../../pages/ExternalMCPServers/ExternalMCPServerDetail';
import { externalMcpServersService } from '../../services/externalMcpServersApi';
import { createAuthMock, mockExternalMCPServer, renderWithProviders } from '../../test/helpers';

const toast = vi.hoisted(() => ({ info: vi.fn(), error: vi.fn() }));
vi.mock('@stoa/shared/components/Toast', () => ({ useToastActions: () => toast }));

const schema = { type: 'object', properties: { query: { type: 'string' } } };
const writeText = vi.mocked(navigator.clipboard.writeText);

async function copySchema() {
  renderWithProviders(
    <Routes>
      <Route path="/external-mcp-servers/:id" element={<ExternalMCPServerDetail />} />
    </Routes>,
    { route: '/external-mcp-servers/srv-1' }
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Copy Schema' }));
}

describe('External MCP tool schema copying', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    writeText.mockResolvedValue(undefined);
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.spyOn(externalMcpServersService, 'getServer').mockResolvedValue({
      ...mockExternalMCPServer({ tools_count: 1 }),
      tools: [
        {
          id: 'tool-1',
          name: 'search',
          namespaced_name: 'linear__search',
          input_schema: schema,
          enabled: true,
          synced_at: '2026-01-01T00:00:00Z',
        },
      ],
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('copies indented JSON and confirms a successful write', async () => {
    await copySchema();

    expect(writeText).toHaveBeenCalledWith(JSON.stringify(schema, null, 2));
    expect(toast.info).toHaveBeenCalledWith('Schema copied', 'Input schema copied to clipboard');
    expect(toast.error).not.toHaveBeenCalled();
  });

  it('shows only an error when the clipboard write rejects', async () => {
    writeText.mockRejectedValueOnce(new Error('Copy denied'));
    await copySchema();

    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('shows an error when the clipboard is unavailable', async () => {
    vi.stubGlobal('navigator', { clipboard: undefined });
    await copySchema();

    expect(toast.error).toHaveBeenCalledTimes(1);
    expect(toast.info).not.toHaveBeenCalled();
  });

  it('waits for the clipboard write to finish before confirming', async () => {
    let finish!: () => void;
    const pending = new Promise<void>((resolve) => {
      finish = resolve;
    });
    writeText.mockReturnValueOnce(pending);
    await copySchema();

    expect(writeText).toHaveBeenCalledTimes(1);
    expect(toast.info).not.toHaveBeenCalled();
    expect(toast.error).not.toHaveBeenCalled();

    finish();
    await waitFor(() => expect(toast.info).toHaveBeenCalledTimes(1));
  });
});
