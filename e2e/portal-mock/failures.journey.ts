// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { once } from 'node:events';
import http from 'node:http';
import net from 'node:net';
import AxeBuilder from '@axe-core/playwright';
import { expect, gateway, json, send, test, TOKEN_MARKER } from './fixtures';

for (const status of [401, 403, 500]) {
  test(`sandbox shows a ${status} answer`, async ({ page, portal: _ }) => {
    await page.route(gateway, (route) => json(route, { detail: `refused ${status}` }, status));
    await page.goto('/apis/orders/test');
    await send(page);
    await expect(page.getByText(`refused ${status}`)).toBeVisible();
    await expect(page.getByText(String(status), { exact: true }).first()).toBeVisible();
  });
}

test('sandbox gives up after the time limit', async ({ page, portal: _ }) => {
  await page.clock.install();
  await page.route(gateway, () => new Promise<void>(() => {}));
  await page.goto('/apis/orders/test');
  await send(page);
  await expect(page.getByRole('button', { name: 'Cancel request' })).toBeVisible();
  await page.clock.fastForward(31_000);
  await expect(page.getByText(/No complete response after 30 seconds/)).toBeVisible();
});

test('catalog reports an outage instead of an empty list', async ({ page, portal }) => {
  portal.override('GET /v1/portal/apis', (route) => json(route, { detail: 'down' }, 500));
  await page.goto('/discover');
  const failure = page.getByRole('heading', { name: 'Failed to load items' });
  await expect(failure).toBeVisible();
  portal.override('GET /v1/portal/apis', (route) => json(route, { apis: [], total: 0 }));
  await page.getByRole('button', { name: 'Got it' }).click(); // the tip covers the button
  await page.getByRole('button', { name: 'Try again' }).click();
  await expect(failure).toBeHidden();
});

test('a refused subscription is explained and can be retried', async ({ page, portal }) => {
  portal.override('POST /v1/subscriptions', (route) => json(route, { detail: 'quota' }, 403));
  await page.goto('/apis/orders');
  await page.getByRole('button', { name: 'Subscribe' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByRole('button', { name: 'Subscribe' }).click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await expect(dialog.getByRole('button', { name: 'Subscribe' })).toBeEnabled();
});

for (const url of ['http://unmocked.test/', 'https://unmocked.test/']) {
  test(`refuses ${url}, which has no mock`, async ({ page, portal: _ }) => {
    await expect(page.goto(url)).rejects.toThrow('ERR_BLOCKED_BY_CLIENT');
  });
}

/** Starts a server on a free port of this machine and returns its address. */
async function listen(server: net.Server): Promise<string> {
  await once(server.listen(0, '127.0.0.1'), 'listening');
  return `127.0.0.1:${(server.address() as net.AddressInfo).port}`;
}

test.describe(() => {
  const pages: Record<string, string> = {
    '/image': '<img src="/redirect">',
    '/prefetch': '<link rel="prefetch" href="/redirect">',
  };
  let contacts: number;
  test.use({
    // A portal that serves these pages, and redirects the rest to a host that has no mock
    baseURL: async ({}, use) => {
      contacts = 0;
      const host = net.createServer((socket) => {
        contacts += 1;
        socket.destroy();
      });
      const location = `https://${await listen(host)}/`; // the policy allows images over https
      const portal = http.createServer(({ url }, response) => {
        if (!pages[url!]) return response.writeHead(302, { location }).end();
        response.writeHead(200, { 'content-type': 'text/html' }).end(pages[url!]);
      });
      await use(`http://${await listen(portal)}`);
      host.close();
      portal.close();
    },
  });

  for (const path of ['/redirect', ...Object.keys(pages)]) {
    test(`refuses a redirect to a host that has no mock: ${path}`, async ({ page, portal: _ }) => {
      const refused = page.waitForEvent('requestfailed');
      await page.goto(path).catch(() => {}); // a refused page is an error for goto()
      expect((await refused).failure()?.errorText).toContain('ERR_BLOCKED_BY_CLIENT');
      expect(contacts).toBe(0);
    });
  }
});

test('the page cannot call a host that is not configured', async ({ page, portal }) => {
  const host = 'https://unconfigured.test/';
  await page.goto('/discover');
  await expect(page.evaluate((url) => fetch(url), host)).rejects.toThrow('Failed to fetch');
  // The browser reports the violation before it refuses the call
  expect(portal.violations.splice(0)).toContainEqual(expect.stringContaining(host));
});

test('the page never shows the session token', async ({ page, portal: _ }) => {
  await page.route(gateway, (route) => json(route, { note: 'sandbox answer' }));
  await page.goto('/apis/orders/test');
  await send(page);
  await expect(page.getByText('sandbox answer')).toBeVisible(); // the page is complete
  await expect(page.locator('body')).not.toContainText(TOKEN_MARKER);
  expect(await page.evaluate(() => JSON.stringify(localStorage))).not.toContain(TOKEN_MARKER);
});

for (const path of ['/discover', '/apis/orders', '/apis/orders/test', '/workspace', '/usage']) {
  test(`${path} has no serious accessibility issue`, async ({ page, portal: _ }) => {
    await page.goto(path);
    await expect(page.getByRole('heading', { level: 1 }).nth(1)).toBeVisible();
    const { violations } = await new AxeBuilder({ page })
      // Toast container of shared/, also used by the console
      .exclude('[aria-label="Notifications"][aria-live]')
      .withTags(['wcag2a', 'wcag2aa'])
      .analyze();
    const serious = violations.filter(
      ({ impact }) => impact === 'serious' || impact === 'critical'
    );
    expect(
      serious.map(({ id, nodes }) => `${id}: ${nodes.map((n) => n.html).join(' | ')}`)
    ).toEqual([]);
  });
}
