// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: a stored `javascript:` address must not become a link.
 *
 * React 19 is not enough on its own. It swaps the script for one that only throws, so a dead
 * `javascript:` link stays on the page, and it keeps the other schemes. The console has to check the
 * address before it renders the link.
 */
import { ToastProvider } from '@stoa/shared/components/Toast';
import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { MCPServersUnified } from '../../pages/MCPServers/MCPServersUnified';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

// A browser reads each of these as `javascript:alert(1)`.
const SCRIPTS = ['javascript:alert(1)', ' JavaScript:alert(1)', 'java\nscript:alert(1)'];

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

/** The address that React puts on a link rendered without any check. */
function uncheckedHref(documentation_url: string) {
  render(<a href={documentation_url}>Documentation</a>);
  return screen.getByRole('link', { name: 'Documentation' }).getAttribute('href');
}

describe('regression/javascript-documentation-link', () => {
  it.each(SCRIPTS)('React drops the script of %j but keeps the link', (documentation_url) => {
    const href = uncheckedHref(documentation_url);
    expect(href).toMatch(/^javascript:throw new Error\(/);
    expect(href).not.toContain('alert(1)');
  });

  it('React keeps an address of another scheme', () => {
    expect(uncheckedHref('ms-settings:privacy')).toBe('ms-settings:privacy');
  });

  it.each(SCRIPTS)('the connector catalog has no link for %j', async (documentation_url) => {
    // A connected and an available connector: each state has its own documentation link.
    const connectors = [true, false].map((is_connected) => ({
      id: `connected-${is_connected}`,
      slug: `connected-${is_connected}`,
      display_name: 'Orders',
      category: 'crm',
      is_connected,
      documentation_url,
    }));
    server.use(
      http.get(`${config.api.baseUrl}/v1/admin/mcp-connectors`, () =>
        HttpResponse.json({ connectors, total_count: connectors.length })
      )
    );
    renderWithProviders(
      <ToastProvider>
        <MCPServersUnified />
      </ToastProvider>,
      { route: '/mcp-servers?tab=catalog' }
    );
    expect(await screen.findAllByText('Orders')).toHaveLength(2);
    expect(screen.queryByRole('link')).toBeNull();
  });
});
