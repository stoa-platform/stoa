// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { Route, Routes } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { useAuth } from '../../contexts/AuthContext';
import { ServerDetailPage } from '../../pages/servers/ServerDetailPage';
import { createAuthMock, mockServerSubscription, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const baseUrl = config.mcp.baseUrl;
const key = 'example-key';
const subscription = mockServerSubscription({ api_key: key });
const api = setupServer(
  http.get('*/v1/mcp/servers/:id', () => HttpResponse.json(subscription.server)),
  http.get('*/v1/mcp/subscriptions', () => HttpResponse.json({ items: [] })),
  http.post('*/v1/mcp/subscriptions', () => HttpResponse.json(subscription))
);
const writeText = vi.fn<(value: string) => Promise<void>>();

async function subscribe(gatewayUrl: string) {
  config.mcp.baseUrl = gatewayUrl;
  renderWithProviders(
    <Routes>
      <Route path="/servers/:serverId" element={<ServerDetailPage />} />
    </Routes>,
    { route: `/servers/${subscription.server_id}` }
  );
  fireEvent.click(await screen.findByRole('button', { name: 'Subscribe & Get API Key' }));
  await screen.findByText('Subscription Created!');
  return screen.getAllByRole('button', { name: 'Copy' });
}

describe('regression/server config with an API key needs https', () => {
  beforeAll(() => api.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue({ ...createAuthMock('tenant-admin'), register: vi.fn() });
    writeText.mockReset().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
  });
  afterEach(() => {
    config.mcp.baseUrl = baseUrl;
    vi.unstubAllGlobals();
  });
  afterAll(() => api.close());

  it('neither shows nor copies a config for a clear text gateway', async () => {
    const copyButtons = await subscribe('http://mcp.acme.test');

    expect(screen.getByRole('alert')).toHaveTextContent('Export is disabled');
    expect(screen.queryByText(/mcpServers/)).not.toBeInTheDocument();
    expect(copyButtons).toHaveLength(2);
    for (const button of copyButtons) {
      expect(button).toBeDisabled();
      fireEvent.click(button);
    }
    expect(writeText).not.toHaveBeenCalled();
  });

  it('still gives the API key, shown only once, for a clear text gateway', async () => {
    await subscribe('http://mcp.acme.test');

    expect(screen.getByText(key)).toBeVisible();
    fireEvent.click(screen.getByTitle('Copy API key'));
    await waitFor(() => expect(writeText).toHaveBeenCalledWith(key));
  });

  it.each(['https://mcp.acme.test', 'http://localhost:8081'])(
    'shows and copies both configs for %s',
    async (gatewayUrl) => {
      const copyButtons = await subscribe(gatewayUrl);

      expect(screen.queryByRole('alert')).not.toBeInTheDocument();
      const previews = screen.getAllByText(/mcpServers/).map((preview) => preview.textContent);
      expect(previews).toHaveLength(2);
      for (const [index, button] of copyButtons.entries()) {
        expect(previews[index]).toContain(`"${gatewayUrl}/mcp/sse"`);
        expect(previews[index]).toContain(key);
        fireEvent.click(button);
        await waitFor(() => expect(writeText).toHaveBeenLastCalledWith(previews[index]));
      }
    }
  );
});
