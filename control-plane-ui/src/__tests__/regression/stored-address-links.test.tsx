// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: only an http(s) address may be shown as an external link.
 *
 * Root cause: the console linked to the stored contract specification, external MCP server, gateway
 * admin and documentation addresses whatever their scheme, and the API does not check all of them.
 */
import type { ReactElement } from 'react';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { Contracts } from '../../pages/Contracts';
import { EUApiCatalog } from '../../pages/EUApiCatalog/EUApiCatalog';
import { ExternalMCPServerDetail } from '../../pages/ExternalMCPServers/ExternalMCPServerDetail';
import { GatewayDetail } from '../../pages/Gateways/GatewayDetail';
import { ConnectorCatalog } from '../../pages/MCPConnectors/ConnectorCatalog';
import { MCPServersUnified } from '../../pages/MCPServers/MCPServersUnified';
import {
  createAuthMock,
  mockExternalMCPServer,
  mockGatewayInstance,
  renderWithProviders,
} from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

const base = `${config.api.baseUrl}/v1`;
const NOT_HTTP = ['javascript:alert(1)', 'ms-settings:privacy', 'service:8080/openapi.json'];

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderPage(page: ReactElement) {
  renderWithProviders(
    <ToastProvider>
      <Routes>
        <Route path="/:id" element={page} />
      </Routes>
    </ToastProvider>,
    { route: '/item-1?tab=catalog' }
  );
}

async function openContract(address: string) {
  const contract = {
    id: 'item-1',
    name: 'orders',
    display_name: 'Orders',
    version: '1.0.0',
    status: 'published',
    openapi_spec_url: address,
    bindings: [],
    created_at: '2026-01-01T00:00:00Z',
  };
  server.use(
    http.get(`${base}/tenants/:tenant/contracts`, () =>
      HttpResponse.json({ items: [contract], total: 1 })
    )
  );
  renderPage(<Contracts />);
  await userEvent.click(await screen.findByText('Orders'));
}

async function openMcpServer(address: string) {
  server.use(
    http.get(`${base}/admin/external-mcp-servers/item-1`, () =>
      HttpResponse.json({ ...mockExternalMCPServer({ base_url: address }), tools: [] })
    )
  );
  renderPage(<ExternalMCPServerDetail />);
}

async function openGateway(address: string) {
  server.use(
    http.get(`${base}/admin/gateways/item-1`, () =>
      HttpResponse.json(mockGatewayInstance({ base_url: address }))
    ),
    http.get(`${base}/admin/gateways/item-1/overview`, () =>
      HttpResponse.json({ detail: 'not found' }, { status: 404 })
    ),
    http.get(`${base}/admin/gateways/item-1/tools`, () => HttpResponse.json([])),
    http.get(`${base}/admin/deployments`, () => HttpResponse.json({ items: [], total: 0 }))
  );
  renderPage(<GatewayDetail />);
}

describe.each([
  ['contract specification', openContract],
  ['external MCP server', openMcpServer],
  ['gateway admin', openGateway],
])('regression/stored-address-links: %s', (_address, open) => {
  it('links to an http(s) address', async () => {
    const address = 'https://service.example.com/openapi.json';
    await open(address);
    expect(await screen.findByRole('link', { name: address })).toHaveAttribute('href', address);
  });

  it.each(NOT_HTTP)('shows %s as plain text', async (address) => {
    await open(address);
    expect((await screen.findByText(address)).closest('a')).toBeNull();
  });
});

function openApiCatalog(documentation_url: string) {
  const entry = { id: 'orders', display_name: 'Orders', country: 'EU', documentation_url };
  server.use(
    http.get(`${base}/discovery/catalog`, () =>
      HttpResponse.json({ entries: [entry], categories: [], total: 1 })
    )
  );
  renderPage(<EUApiCatalog />);
}

/** Serves a connected and an available connector: each state has its own documentation link. */
const openConnectors = (page: ReactElement) => (documentation_url: string) => {
  const connectors = [true, false].map((is_connected) => ({
    id: `connected-${is_connected}`,
    slug: `connected-${is_connected}`,
    display_name: 'Orders',
    category: 'crm',
    is_connected,
    documentation_url,
  }));
  server.use(
    http.get(`${base}/admin/mcp-connectors`, () =>
      HttpResponse.json({ connectors, total_count: connectors.length })
    )
  );
  renderPage(page);
};

describe.each([
  ['EU API catalog', openApiCatalog, 1],
  ['MCP servers catalog', openConnectors(<MCPServersUnified />), 2],
  ['connector catalog', openConnectors(<ConnectorCatalog />), 2],
])('regression/stored-address-links: %s documentation', (_page, open, cards) => {
  it('links to an http(s) address', async () => {
    const address = 'https://docs.example.com/orders';
    open(address);
    expect(await screen.findAllByText('Orders')).toHaveLength(cards);
    const links = screen.getAllByRole('link').map((link) => link.getAttribute('href'));
    expect(links).toEqual(Array(cards).fill(address));
  });

  it.each(NOT_HTTP)('has no link for %s', async (address) => {
    open(address);
    expect(await screen.findAllByText('Orders')).toHaveLength(cards);
    expect(screen.queryByRole('link')).toBeNull();
  });
});
