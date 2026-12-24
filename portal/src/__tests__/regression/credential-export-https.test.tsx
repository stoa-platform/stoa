// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ExportConfigModal } from '../../components/subscriptions/ExportConfigModal';
import { config } from '../../config';
import { ServiceAccountsPage } from '../../pages/service-accounts/ServiceAccountsPage';
import { mockServerSubscription, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';
import { isSafeForCredentials } from '../../utils/credentialUrl';

const baseUrl = config.mcp.baseUrl;
const created = { id: 'sa-1', client_id: 'demo-id', client_secret: 'demo', name: 'Demo' };

describe('regression/credential export needs https', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => {
    server.resetHandlers();
    config.mcp.baseUrl = baseUrl;
  });
  afterAll(() => server.close());

  it.each([
    ['https://mcp.acme.test', true],
    ['http://localhost:8081', true],
    ['http://127.0.0.1:8081', true],
    ['http://[::1]:8081', true],
    ['http://mcp.acme.test', false],
    ['http://localhost.acme.test', false],
    ['http://localhost@acme.test', false],
    ['ftp://localhost', false],
    ['', false],
  ])('%s: safe=%s', (url, safe) => expect(isSafeForCredentials(url)).toBe(safe));

  it('refuses to build a config with credentials for a clear text gateway', () => {
    config.mcp.baseUrl = 'http://mcp.acme.test';
    const subscription = { ...mockServerSubscription(), tool_id: 'Weather', expires_at: null };
    renderWithProviders(<ExportConfigModal subscription={subscription} isOpen onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: 'demo-id' } });
    fireEvent.change(screen.getByLabelText('Client Secret'), { target: { value: 'demo' } });

    expect(screen.getByRole('alert')).toHaveTextContent('Export is disabled');
    expect(screen.queryByText(/mcpServers/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copy' })).toBeDisabled();
  });

  it.each([
    ['http://mcp.acme.test', false],
    ['https://mcp.acme.test', true],
  ])('new service account on %s: download enabled=%s', async (url, enabled) => {
    config.mcp.baseUrl = url;
    server.use(
      http.get('*/v1/service-accounts', () => HttpResponse.json([])),
      http.post('*/v1/service-accounts', () => HttpResponse.json(created))
    );
    renderWithProviders(<ServiceAccountsPage />);
    fireEvent.click(screen.getByRole('button', { name: 'Create Service Account' }));
    fireEvent.change(screen.getAllByRole('textbox')[0], { target: { value: 'Demo' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create' }));

    const download = await screen.findByRole('button', { name: 'Download MCP Config' });
    expect(download.hasAttribute('disabled')).toBe(!enabled);
    expect(screen.queryAllByText(/Export is disabled/)).toHaveLength(enabled ? 0 : 1);
  });
});
