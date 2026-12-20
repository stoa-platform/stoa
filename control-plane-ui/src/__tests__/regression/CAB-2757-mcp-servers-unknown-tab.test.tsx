import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { config } from '../../config';
import { MCPServersUnified } from '../../pages/MCPServers/MCPServersUnified';
import { mockExternalMCPServer, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/CAB-2757', () => {
  it('lists platform servers when the tab query is unknown', async () => {
    const platformServer = mockExternalMCPServer({
      display_name: 'Platform Tools',
      is_platform: true,
    });
    server.use(
      http.get(`${config.api.baseUrl}/v1/admin/external-mcp-servers`, () =>
        HttpResponse.json({ servers: [platformServer], total_count: 1 })
      )
    );

    renderWithProviders(
      <ToastProvider>
        <MCPServersUnified />
      </ToastProvider>,
      { route: '/mcp-servers?tab=unknown' }
    );

    expect(await screen.findByRole('heading', { name: platformServer.display_name })).toBeVisible();
  });
});
