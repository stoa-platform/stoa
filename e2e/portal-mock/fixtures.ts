// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { readFileSync } from 'node:fs';
import { test as base, expect, type Page, type Route } from '@playwright/test';

export const DOMAIN = 'portal.test';
export const TOKEN_MARKER = 'e2e-signature';

const nginx = readFileSync(new URL('../../portal/nginx.conf.template', import.meta.url), 'utf8');
const csp = /Content-Security-Policy "([^"]+)"/.exec(nginx)?.[1].trim();
// Without a policy, the check on violations would pass while testing nothing
if (!csp) throw new Error('No Content-Security-Policy found in portal/nginx.conf.template');

const authority = `https://auth.${DOMAIN}/realms/stoa`;
const profile = { sub: 'user-1', name: 'Dev Example', email: 'dev@example.test' };
const claims = { ...profile, tenant_id: 'acme', realm_access: { roles: ['devops'] } };
const accessToken = `h.${Buffer.from(JSON.stringify(claims)).toString('base64url')}.${TOKEN_MARKER}`;
const session = {
  access_token: accessToken,
  token_type: 'Bearer',
  scope: 'openid profile email',
  profile,
  expires_at: 9999999999,
};

const api = {
  id: 'orders',
  name: 'orders',
  display_name: 'Orders API',
  version: '1.0.0',
  description: 'Order management',
  tenant_id: 'acme',
  status: 'published',
  is_promoted: true,
};
const list = (items: unknown[]) => ({ items, total: items.length, page: 1, total_pages: 1 });
const subscription = {
  id: 'sub-1',
  application_id: 'app-1',
  application_name: 'shop',
  api_id: 'orders',
  api_name: 'orders',
  api_version: '1.0.0',
  tenant_id: 'acme',
  plan_id: 'plan-1',
  plan_name: 'Starter',
  status: 'active',
  created_at: '2026-12-01T00:00:00Z',
};

const responses: Record<string, unknown> = {
  'GET /v1/me': {
    user_id: 'user-1',
    tenant_id: 'acme',
    roles: ['devops'],
    permissions: ['apis:read'],
    effective_scopes: ['stoa:catalog:read', 'stoa:subscriptions:write', 'stoa:tools:execute'],
  },
  'GET /v1/environments': {
    environments: [{ name: 'prod', label: 'Production', mode: 'full', is_current: true }],
  },
  'GET /v1/portal/apis': { apis: [api], total: 1, page: 1, page_size: 100 },
  'GET /v1/portal/apis/orders': api,
  'GET /v1/portal/apis/orders/openapi': { openapi: '3.0.0', paths: {} },
  'GET /v1/portal/api-categories': [],
  'GET /v1/portal/api-universes': [],
  'GET /v1/mcp/servers': { servers: [], total_count: 0 },
  'GET /v1/applications': list([{ id: 'app-1', name: 'shop', status: 'active' }]),
  'GET /v1/portal/plans/acme': list([
    { id: 'plan-1', slug: 'starter', name: 'Starter', status: 'active', requires_approval: false },
  ]),
  'POST /v1/subscriptions': subscription,
};

const cors = {
  'access-control-allow-origin': '*',
  'access-control-allow-headers': '*, authorization, content-type',
  'access-control-allow-methods': '*',
};
export const json = (route: Route, body: unknown, status = 200) =>
  route.fulfill({
    status,
    headers: {
      ...cors,
      'access-control-allow-origin': route.request().headers().origin ?? '*',
      'access-control-allow-credentials': 'true',
    },
    contentType: 'application/json',
    body: JSON.stringify(body),
  });

interface Portal {
  /** Replaces the answer of one control plane operation, e.g. `GET /v1/portal/apis`. */
  override(operation: string, answer: (route: Route) => Promise<void>): void;
  /** Bodies received by the control plane for an operation. */
  bodies(operation: string): unknown[];
}

export const test = base.extend<{ portal: Portal }>({
  portal: async ({ page, context, baseURL }, use) => {
    const overrides = new Map<string, (route: Route) => Promise<void>>();
    const received = new Map<string, unknown[]>();
    const violations: string[] = [];
    page.on('console', (message) => {
      if (message.text().includes('Content Security Policy')) violations.push(message.text());
    });

    // Only the tested portal is reachable. Every other destination needs a mock: the routes of
    // the page, below and in the tests, come before this one
    const portalOrigin = new URL(baseURL!).origin;
    await context.route('**/*', (route) =>
      new URL(route.request().url()).origin === portalOrigin
        ? route.continue()
        : route.abort('blockedbyclient')
    );
    await page.route('**/*', async (route) => {
      const isDocument = route.request().resourceType() === 'document';
      const isPortal = new URL(route.request().url()).origin === portalOrigin;
      if (!isDocument || !isPortal) return route.fallback();
      // A redirect skips the routes, whether fetch() or the browser follows it: refuse it
      const response = await route.fetch({ maxRedirects: 0 });
      if (response.headers().location) return route.abort('blockedbyclient');
      await route.fulfill({
        response,
        headers: { ...response.headers(), 'content-security-policy': csp },
      });
    });
    await page.route('**/runtime-config.js', (route) =>
      route.fulfill({
        contentType: 'text/javascript',
        body: `window.__STOA_RUNTIME__ = { VITE_BASE_DOMAIN: '${DOMAIN}' };`,
      })
    );
    await page.route(`${authority}/.well-known/openid-configuration`, (route) =>
      json(route, {
        issuer: authority,
        authorization_endpoint: `${authority}/auth`,
        token_endpoint: `${authority}/token`,
        end_session_endpoint: `${authority}/logout`,
      })
    );
    await page.route(`${authority}/logout*`, (route) =>
      route.fulfill({ contentType: 'text/html', body: '<h1>Signed out</h1>' })
    );
    await page.route(`https://api.${DOMAIN}/**`, async (route) => {
      const request = route.request();
      if (request.method() === 'OPTIONS') return json(route, {});
      const operation = `${request.method()} ${new URL(request.url()).pathname}`;
      received.set(operation, [...(received.get(operation) ?? []), request.postDataJSON()]);
      const override = overrides.get(operation);
      if (override) return override(route);
      const known = operation in responses;
      return json(route, known ? responses[operation] : { detail: 'Not found' }, known ? 200 : 404);
    });

    // Signed in once: a later visit after sign-out must stay signed out
    await page.addInitScript(
      ([key, value]) => {
        if (localStorage.getItem('e2e-seeded')) return;
        localStorage.setItem('e2e-seeded', '1');
        sessionStorage.setItem(key, value);
      },
      [`oidc.user:${authority}:stoa-portal`, JSON.stringify(session)]
    );

    await use({
      override: (operation, answer) => void overrides.set(operation, answer),
      bodies: (operation) => received.get(operation) ?? [],
    });
    expect(violations, 'Content-Security-Policy violations').toEqual([]);
  },
});
export { expect };

export const gateway = `https://apis.${DOMAIN}/**`;

/** Sends the sandbox request, accepting the production warning. */
export async function send(page: Page) {
  await page.getByRole('button', { name: 'Send' }).click();
  const consent = page.getByRole('checkbox', { name: /I understand/ });
  await consent.check();
  await page
    .getByRole('dialog')
    .getByRole('button', { name: /Confirm|Continue|Proceed/ })
    .click();
}
