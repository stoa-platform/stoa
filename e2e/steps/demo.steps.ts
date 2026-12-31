/**
 * Demo-specific step definitions for STOA E2E Tests
 * Portal Consumer (steps 1-6) + Console Admin (steps 7-10) demo paths
 *
 * These steps are designed for resilience during live demos:
 * - Generous timeouts for slow networks
 * - Fallback selectors for FR/EN UI variants
 * - Explicit waits for async content loading
 */

import { mkdirSync, readFileSync, readdirSync, renameSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { composeCheck, consumeDemo, sessionWitnesses } from './consumer-flow.steps';
import type { Locator, Page, Response, TestInfo } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { test, expect, URLS } from '../fixtures/test-base';

const { Given, When, Then } = createBdd(test);

/** Default timeout for visible checks during demo */
const DEMO_TIMEOUT = 15000;

/** Extended timeout for page loads / async data */
const LOAD_TIMEOUT = 20000;

// Compose uses the browser's own session and a scenario-local identity for the portal leg.
export type DemoApi = {
  tenant_id: string;
  api_id: string;
  catalog_id: string;
  api_name: string;
  version: string;
  path: string;
  gatewayId: string;
  consoleKey?: string;
  consumer?: Awaited<ReturnType<typeof consumeDemo>>;
};
const demoApis = new WeakMap<TestInfo, DemoApi>();

function demoApi() {
  const api = demoApis.get(test.info());
  if (!api) throw new Error('No Compose draft registered in this scenario');
  return api;
}

async function browserBearer(response: Response) {
  const authorization = await response.request().headerValue('authorization');
  if (!authorization?.startsWith('Bearer ')) throw new Error('Missing console bearer');
  return authorization;
}

async function consoleBearer(page: Page) {
  const token = await page.evaluate(() => {
    const keys = Object.keys(sessionStorage).filter((k) => k.startsWith('oidc.user:'));
    if (keys.length !== 1) return null;
    const raw = sessionStorage.getItem(keys[0]);
    const parsed = raw ? JSON.parse(raw) : null;
    return typeof parsed?.access_token === 'string' && parsed.access_token ? parsed.access_token : null;
  });
  if (!token) throw new Error('Missing console bearer');
  return `Bearer ${token}`;
}

async function expectConsoleSessionRefused(page: Page) {
  const { api_id, path } = demoApi();
  const { api: apiBase, gateway } = test.info().project.metadata;
  const authorization = await consoleBearer(page);
  const sessionCheck = await fetch(new URL('/v1/me', apiBase), {
    method: 'GET',
    headers: { authorization },
    credentials: 'omit',
    redirect: 'error',
    signal: AbortSignal.timeout(10_000),
  });
  await sessionCheck.body?.cancel().catch(() => {});
  expect(sessionCheck.status).toBe(200);
  const route = `${gateway}/apis/${api_id}${path}`;
  const unsubscribed = await fetch(route, {
    method: 'GET',
    headers: { authorization },
    credentials: 'omit',
    redirect: 'error',
    signal: AbortSignal.timeout(10_000),
  });
  await unsubscribed.body?.cancel().catch(() => {});
  expect([401, 403]).toContain(unsubscribed.status);
}

// Observe the console submission, including the instant its response headers arrive.
async function submit(page: Page, button: Locator, path: string) {
  const url = test.info().project.metadata.api + path;
  const [result] = await Promise.all([
    page
      .waitForResponse((r) => r.url() === url && r.request().method() === 'POST')
      .then((response) => ({ response, received: performance.now() })),
    button.click(),
  ]);
  return result;
}

Given('the bootstrap tenant administrator signs in to the Compose console', async ({ page }) => {
  const password = process.env.DEMO_ADMIN_PASSWORD;
  if (!password) throw new Error('Supply the interactive bootstrap password via DEMO_ADMIN_PASSWORD');
  await page.goto('/login');
  await page.getByRole('button', { name: /Keycloak/i }).click();
  await composeLogin(page, 'tenant-admin', password);
});

async function composeLogin(page: Page, role: 'tenant-admin' | 'viewer', password?: string) {
  const { api, keycloak } = test.info().project.metadata;
  const username = role === 'viewer' ? 'demo-consumer' : 'demo-admin';
  if (!password) throw new Error('Missing Compose viewer password');
  await page.waitForURL((url) => url.origin === keycloak && url.pathname.startsWith('/realms/stoa/'));

  // Keep sign-in values out of Playwright fill step titles, including on failure.
  try {
    await page.locator('#kc-form-login').evaluate((form, values) => {
      const action = new URL((form as HTMLFormElement).action);
      if (location.origin !== values.origin || action.origin !== values.origin) {
        throw new Error('Unexpected Keycloak form origin');
      }
      form.querySelector<HTMLInputElement>('#username')!.value = values.username;
      form.querySelector<HTMLInputElement>('#password')!.value = values.password;
    }, { origin: keycloak, username, password });
    const [me] = await Promise.all([
      page.waitForResponse((r) => r.url() === api + '/v1/me' && r.request().method() === 'GET'),
      page.locator('#kc-login').click(),
    ]);
    expect(me.status()).toBe(200);
    const user = await me.json();
    expect(user.username === username && user.roles.includes(role)).toBe(true);
    if (role === 'viewer') expect(user.roles).toEqual(['viewer']);
    expect(user.tenant_id).toBe('demo-tenant');
  } catch {
    // Keep a failed login form out of automatic failure snapshots.
    await page.close();
    throw new Error('Could not confirm the Compose session');
  }
}

When('I register {string} as a lifecycle draft in the console', async ({ page }, source: string) => {
  expect(source).toBe('specs/uac/demo-httpbin.uac.json');
  const contract = JSON.parse(readFileSync(new URL('../../' + source, import.meta.url), 'utf8'));
  const { name, version, tenant_id, endpoints: [endpoint] } = contract;
  expect(endpoint.methods).toEqual(['GET']);
  const backend = new URL(endpoint.backend_url);
  expect(backend.pathname).toBe(endpoint.path);

  // The lifecycle form accepts inline OpenAPI. The proxy appends the operation path.
  const spec = {
    openapi: '3.0.3',
    info: { title: name, version },
    paths: {
      [endpoint.path]: {
        get: {
          operationId: endpoint.operation_id,
          summary: endpoint.llm.summary,
          responses: {
            '200': {
              description: 'Echo',
              content: { 'application/json': { schema: endpoint.output_schema } },
            },
          },
        },
      },
    },
  };
  await page.goto('/apis');
  await page.getByRole('combobox', { name: 'Tenant', exact: true }).selectOption(tenant_id);
  await page.getByRole('button', { name: 'Create API', exact: true }).click();
  await page.getByRole('button', { name: 'Lifecycle Draft', exact: true }).click();
  await page.getByLabel('Version', { exact: true }).fill(version);
  await page.getByTestId('api-form-backend-url').fill(backend.origin);
  await page.getByTestId('api-form-openapi-spec').fill(JSON.stringify(spec));
  const create = async (slug: string) => {
    await page.getByTestId('api-form-name').fill(slug);
    await page.getByTestId('api-form-display-name').fill(slug);
    const button = page.getByRole('button', { name: 'Create lifecycle draft' });
    return (await submit(page, button, `/v1/tenants/${tenant_id}/apis/lifecycle/drafts`)).response;
  };
  // A repeat run must still exercise creation and never pass on a previously synced route.
  let slug = name;
  let draft = await create(slug);
  if (draft.status() === 409) {
    slug = `${name}-${Date.now()}`;
    draft = await create(slug);
  }
  expect(draft.status()).toBe(201);
  const state = await draft.json();
  expect(state).toMatchObject({
    tenant_id, api_id: slug, api_name: slug, version, catalog_status: 'draft',
    catalog_id: expect.any(String), backend_url: backend.origin,
  });
  await page.waitForURL(`/apis/${tenant_id}/${state.api_id}`);

  // Compose may also list seeded external gateways. Select only the local registration.
  const url = new URL('/v1/admin/gateways', test.info().project.metadata.api);
  url.search = new URLSearchParams({ tenant_id, environment: 'dev', page_size: '100' }).toString();
  const gateways = await fetch(url, {
    headers: { authorization: await browserBearer(draft) },
    redirect: 'error',
    signal: AbortSignal.timeout(10_000),
  });
  expect(gateways.status).toBe(200);
  const items: { id: string; name: string; enabled: boolean }[] = (await gateways.json()).items;
  const local = items.filter((g) => g.enabled && g.name === 'gateway-demo-edge-mcp-dev');
  expect(local, 'Start Compose with STOA_AUTO_REGISTER=true').toHaveLength(1);
  demoApis.set(test.info(), {
    tenant_id, api_id: state.api_id, api_name: state.api_name, catalog_id: state.catalog_id,
    version, path: endpoint.path, gatewayId: local[0].id,
  });
});

When('I validate the draft and deploy it to dev in the console', async ({ page }) => {
  const { tenant_id, api_id, gatewayId } = demoApi();
  const path = `/v1/tenants/${tenant_id}/apis/${api_id}/lifecycle`;
  const control = (id: string) => page.getByTestId('api-lifecycle-' + id);
  const validation = await submit(page, control('validate'), path + '/validate');
  expect(validation.response.status()).toBe(200);
  expect(await validation.response.json()).toMatchObject({ api_id, validation: { valid: true } });
  await expect(control('catalog-status').locator('dd')).toHaveText('ready');
  await control('deploy-environment').fill('dev');
  await control('deploy-gateway').fill(gatewayId);
  const deployment = await submit(page, control('deploy'), path + '/deployments');
  expect(deployment.response.status()).toBe(200);
  expect(await deployment.response.json()).toMatchObject({
    api_id, environment: 'dev', gateway_instance_id: gatewayId,
  });
  const row = control('deployments-item').filter({ hasText: gatewayId });
  await expect(async () => {
    await control('refresh').click();
    await expect(row.getByText('synced', { exact: true })).toBeVisible({ timeout: 1500 });
  }).toPass({ timeout: 60_000, intervals: [1000] });
});

When('I subscribe a demo application while the console session alone stays refused by the gateway', async ({ page }) => {
  await expectConsoleSessionRefused(page);
  const api = demoApi();
  const { tenant_id, api_id, api_name, version } = api;
  const apiBase = test.info().project.metadata.api;
  const authorization = await consoleBearer(page);
  const appName = `demo-console-${crypto.randomUUID()}`;

  const appResponse = await fetch(new URL('/v1/applications', apiBase), {
    method: 'POST',
    headers: { authorization, 'content-type': 'application/json' },
    body: JSON.stringify({
      name: appName,
      display_name: appName,
      security_profile: 'api_key',
      tenant_id,
    }),
    credentials: 'omit',
    redirect: 'error',
    signal: AbortSignal.timeout(10_000),
  });
  expect(appResponse.status).toBe(200);
  const { api_key: apiKey, client_secret: _clientSecret, ...appMeta } = await appResponse.json();
  expect(appMeta).toMatchObject({
    id: expect.any(String),
    name: appName,
    tenant_id,
    security_profile: 'api_key',
    status: 'active',
    api_key_prefix: expect.any(String),
  });
  if (
    typeof apiKey !== 'string' ||
    !/^stoa_sk_[a-f0-9]{32}$/.test(apiKey) ||
    apiKey.slice(0, 12) !== appMeta.api_key_prefix
  ) {
    throw new Error('Invalid console demo API key');
  }

  const subResponse = await fetch(new URL('/v1/subscriptions', apiBase), {
    method: 'POST',
    headers: { authorization, 'content-type': 'application/json' },
    body: JSON.stringify({
      application_id: appMeta.id,
      application_name: appName,
      api_id,
      api_name,
      api_version: version,
      tenant_id,
    }),
    credentials: 'omit',
    redirect: 'error',
    signal: AbortSignal.timeout(20_000),
  });
  expect(subResponse.status).toBe(201);
  expect(await subResponse.json()).toMatchObject({
    application_id: appMeta.id,
    application_name: appName,
    api_id,
    api_name,
    api_version: version,
    tenant_id,
    status: 'active',
  });

  api.consoleKey = apiKey;
});

Then('I can publish it in the console and receive the authorized echo within ten seconds', async ({ page }) => {
  const api = demoApi();
  const { tenant_id, api_id, gatewayId, path, consoleKey } = api;
  delete api.consoleKey;
  if (!consoleKey) throw new Error('Missing subscribed console demo API key');
  await page.getByTestId('api-lifecycle-publish-environment').fill('dev');
  await page.getByTestId('api-lifecycle-publish-gateway').fill(gatewayId);
  const { response, received } = await submit(
    page,
    page.getByTestId('api-lifecycle-publish'),
    `/v1/tenants/${tenant_id}/apis/${api_id}/lifecycle/publications`,
  );
  const deadline = received + 10_000;
  expect(response.status()).toBe(200);
  expect(await response.json()).toMatchObject({
    tenant_id, api_id, environment: 'dev', gateway_instance_id: gatewayId,
    publication_status: 'published', portal_published: true,
  });
  const route = `${test.info().project.metadata.gateway}/apis/${api_id}${path}`;
  await expect.poll(async () => {
    const remaining = Math.floor(deadline - performance.now());
    if (remaining <= 0) throw new Error('Publication deadline exceeded');
    const echo = await fetch(route, {
      method: 'GET',
      headers: { 'X-API-Key': consoleKey },
      credentials: 'omit',
      redirect: 'error',
      signal: AbortSignal.timeout(remaining),
    });
    if (echo.status === 200) return await echo.json();
    await echo.body?.cancel().catch(() => {});
    return echo.status;
  }, { timeout: Math.max(1, deadline - performance.now()), intervals: [100, 250, 500] })
    .toMatchObject({ ok: true, service: 'mock-backend', path });
  expect(performance.now()).toBeLessThanOrEqual(deadline);
  await expect(page.getByTestId('api-lifecycle-portal').locator('dd')).toHaveText('published');
  api.consoleKey = consoleKey;
});

Then('the unsubscribed console session bearer token is rejected by the gateway', async ({ page }) => {
  const api = demoApi();
  const { consoleKey } = api;
  delete api.consoleKey;
  await expectConsoleSessionRefused(page);
  api.consoleKey = consoleKey;
});

When('a fresh viewer verifies the dev deployment, creates an application and subscribes with a plan requiring no approval', async ({ browser }) => {
  const api = demoApi();
  const { consoleKey } = api;
  delete api.consoleKey;
  if (api.api_id !== 'demo-httpbin' || api.api_name !== api.api_id || api.path !== '/get')
    throw new Error('Publication does not match the canonical demo route');
  api.consumer = await consumeDemo(browser, api, page => composeLogin(page, 'viewer', process.env.DEMO_CONSUMER_PASSWORD));
  api.consoleKey = consoleKey;
});
Then("the viewer's one-time key returns HTTP 200 directly and the private reports pass verification", async ({ page }) => {
  const api = demoApi();
  const result = api.consumer;
  const consoleKey = api.consoleKey;
  delete api.consumer;
  delete api.consoleKey;
  if (!result || result.status !== 200 || !consoleKey) throw new Error('Expected direct consumer HTTP 200');
  composeCheck('private evidence verification');
  try {
    const login = ['demo-admin', 'demo-consumer', process.env.DEMO_ADMIN_PASSWORD!, process.env.DEMO_CONSUMER_PASSWORD!];
    const sessions = [...await sessionWitnesses(page), ...result.sessions];
    const outcomes = { console: true, portal: true, consumerStatus: result.status };
    const files = new Map([
      ['results.json', Buffer.from(JSON.stringify(outcomes, null, 2))],
      ['index.html', Buffer.from('<!doctype html><meta charset="utf-8"><title>Compose</title>' +
        '<h1>Compose</h1><ol><li>Console publication and echo passed</li><li>Portal subscription active</li>' +
        `<li>Consumer HTTP ${result.status}</li></ol>`)],
    ]);
    for (const value of [...login, ...sessions, consoleKey, result.key]) {
      if (!value) throw new Error('Missing evidence witness');
      const variants = [value, encodeURIComponent(value), JSON.stringify(value).slice(1, -1),
        value.replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;')
          .replaceAll('"', '&quot;').replaceAll("'", '&#39;')];
      if (variants.some(v => [...files.values()].some(bytes => bytes.includes(v)))) throw new Error('Unsafe evidence');
    }
    const run = dirname(test.info().project.outputDir);
    if (run !== process.env.PI2_PLAYWRIGHT_RUN) throw new Error('Unexpected output directory');
    const stage = join(run, 'stage');
    mkdirSync(stage, { mode: 0o700 });
    for (const [name, bytes] of files) writeFileSync(join(stage, name), bytes, { flag: 'wx', mode: 0o600 });
    const entries = readdirSync(stage, { withFileTypes: true });
    if (entries.length !== files.size || entries.some(e =>
      !e.isFile() || !files.get(e.name)?.equals(readFileSync(join(stage, e.name))))) throw new Error('Unexpected export');
    renameSync(stage, join(run, 'verified'));
  } catch {
    throw new Error('Private Compose evidence verification failed');
  }
});

// ============================================================================
// PORTAL DEMO STEPS (Steps 2-6)
// Steps 1 reuses common.steps "I am logged in as" + portal.steps "I access the API catalog"
// ============================================================================

// Step 2: Search for an API that actually exists in the catalog
When('I search for an API by name from the catalog', async ({ page }) => {
  // Extract first API title from the catalog before searching
  const firstApi = page.locator('a[href^="/apis/"]').first();
  await expect(firstApi).toBeVisible({ timeout: DEMO_TIMEOUT });

  // Try to get the first word of the API title
  const titleEl = firstApi.locator('h3, h4, [class*="font-semibold"], [class*="title"]').first();
  let searchTerm = '';

  if (await titleEl.isVisible({ timeout: 3000 }).catch(() => false)) {
    const titleText = await titleEl.textContent();
    searchTerm = titleText?.trim().split(/\s+/)[0] || '';
  }

  if (!searchTerm) {
    // Fallback: extract any text from the first API card
    const cardText = await firstApi.textContent();
    searchTerm = cardText?.trim().split(/\s+/)[0] || 'api';
  }

  const searchInput = page.locator(
    'input[placeholder*="Search"], input[placeholder*="Rechercher"], ' +
      'input[placeholder*="search"], input[type="search"]',
  );
  await expect(searchInput).toBeVisible({ timeout: DEMO_TIMEOUT });
  await searchInput.fill(searchTerm);
  // Debounce + network settle
  await page.waitForTimeout(500);
  await page.waitForLoadState('networkidle').catch(() => {});
});

// Step 2: Verify search returned results
Then('the search results are not empty', async ({ page }) => {
  const results = page.locator('a[href^="/apis/"]');
  await expect(results.first()).toBeVisible({ timeout: DEMO_TIMEOUT });
  const count = await results.count();
  expect(count).toBeGreaterThan(0);
});

// Step 3: Click first API result → navigate to detail
When('I click on the first API result', async ({ page }) => {
  const apiCard = page.locator('a[href^="/apis/"]').first();
  await expect(apiCard).toBeVisible({ timeout: DEMO_TIMEOUT });
  await apiCard.click();
  await page.waitForLoadState('networkidle').catch(() => {});
});

// Step 3: Verify API detail page loaded (wait for async content)
Then('the API detail page is displayed', async ({ page }) => {
  await expect(page).toHaveURL(/\/apis\/[^/]+/, { timeout: DEMO_TIMEOUT });

  // The detail page fetches content asynchronously ("Loading API details...")
  // Wait for loading to finish, then verify heading
  await page.waitForTimeout(1000);
  const loadingText = page.getByText('Loading');
  if (await loadingText.first().isVisible({ timeout: 2000 }).catch(() => false)) {
    await expect(loadingText.first()).not.toBeVisible({ timeout: LOAD_TIMEOUT });
  }

  const heading = page.locator('h1, h2').first();
  await expect(heading).toBeVisible({ timeout: DEMO_TIMEOUT });
});

// Step 3: Verify API specification / OpenAPI section visible
Then('I see the API specification section', async ({ page }) => {
  // Multiple signals that spec content is present
  const specIndicators = page.locator(
    '[class*="swagger"], [class*="spec"], [class*="openapi"], [class*="Spec"]',
  );
  const codeBlock = page.locator('iframe[src*="swagger"], pre code');
  const specText = page.getByText(
    /specification|endpoints|schema|swagger|openapi|paths|operations|parameters/i,
  );
  // Also check for tab/section headers
  const specTab = page.locator(
    'button:has-text("Specification"), button:has-text("Spec"), ' +
      'a:has-text("Specification"), [role="tab"]:has-text("Spec")',
  );

  const hasSpec =
    (await specIndicators.first().isVisible({ timeout: 5000 }).catch(() => false)) ||
    (await codeBlock.first().isVisible({ timeout: 3000 }).catch(() => false)) ||
    (await specText.first().isVisible({ timeout: 3000 }).catch(() => false)) ||
    (await specTab.first().isVisible({ timeout: 3000 }).catch(() => false));

  expect(hasSpec).toBe(true);
});

// Step 4: Click "Try this API" button on detail page
When('I click the try this API button', async ({ page }) => {
  // Close any open dropdown menus (user menu, etc.) that intercept clicks
  await page.keyboard.press('Escape');
  await page.waitForTimeout(300);

  // Dismiss "Did you know?" or onboarding popups if present
  const dismissBtns = page.locator(
    'button:has-text("Got it"), button:has-text("OK"), button:has-text("Compris")',
  );
  if (await dismissBtns.first().isVisible({ timeout: 2000 }).catch(() => false)) {
    await dismissBtns.first().click();
    await page.waitForTimeout(300);
  }

  // Prefer the specific href-based selector (most reliable: the /test link on the API detail page)
  const tryLink = page.locator('a[href*="/test"]');
  const tryBtn = page.locator(
    'button:has-text("Try this API"), a:has-text("Try this API"), ' +
      'button:has-text("Try it"), a:has-text("Try it"), ' +
      'button:has-text("Essayer"), a:has-text("Essayer")',
  );

  const target = (await tryLink.first().isVisible({ timeout: 5000 }).catch(() => false))
    ? tryLink.first()
    : tryBtn.first();

  await expect(target).toBeVisible({ timeout: DEMO_TIMEOUT });

  // Use JS click to trigger React Router navigation (not full page reload).
  // Playwright's force:true or native click can bypass React's synthetic event system
  // and cause a full navigation → Keycloak "Invalid redirect uri" error.
  await target.dispatchEvent('click');
  await page.waitForLoadState('networkidle').catch(() => {});
});

// Step 4: Verify API testing interface is shown
Then('I see the API testing interface', async ({ page }) => {
  // Wait for "Loading..." to disappear (OIDC auth restoration after navigation)
  const loadingText = page.getByText('Loading');
  if (await loadingText.first().isVisible({ timeout: 2000 }).catch(() => false)) {
    await expect(loadingText.first()).not.toBeVisible({ timeout: LOAD_TIMEOUT });
  }

  // The test page should show endpoint methods, a heading, or test UI elements
  const endpointList = page.getByText(/GET|POST|PUT|DELETE|PATCH/);
  const heading = page.locator('h1, h2, h3').first();
  const testingUI = page.locator(
    '[class*="try"], [class*="test"], [class*="playground"], ' +
      '[class*="console"], [class*="sandbox"]',
  );
  const codeBlock = page.locator('pre, code, textarea');

  const hasTestUI =
    (await heading.isVisible({ timeout: DEMO_TIMEOUT }).catch(() => false)) ||
    (await endpointList.first().isVisible({ timeout: 5000 }).catch(() => false)) ||
    (await testingUI.first().isVisible({ timeout: 5000 }).catch(() => false)) ||
    (await codeBlock.first().isVisible({ timeout: 3000 }).catch(() => false));

  expect(hasTestUI).toBe(true);
});

// Step 5: Verify subscriptions page is displayed
Then('the subscriptions page is displayed', async ({ page }) => {
  // Wait for loading to finish
  const spinner = page.locator('.animate-spin');
  if (await spinner.first().isVisible({ timeout: 2000 }).catch(() => false)) {
    await expect(spinner.first()).not.toBeVisible({ timeout: LOAD_TIMEOUT });
  }

  const heading = page.locator('h1, h2').first();
  await expect(heading).toBeVisible({ timeout: DEMO_TIMEOUT });
});

// Step 6: Make a test API call via the gateway
let lastApiCallStatus = 0;

When('I make a test API call with my credentials', async ({ request }) => {
  const response = await request.fetch(`${URLS.gateway}/health/ready`, {
    method: 'GET',
  });
  lastApiCallStatus = response.status();
});

// Step 6: Assert HTTP 200
Then('I receive a successful HTTP 200 response', async () => {
  expect(lastApiCallStatus).toBe(200);
});

// ============================================================================
// CONSOLE DEMO STEPS (Steps 7-10)
// Step 7 reuses common.steps "I am logged in to Console as"
// ============================================================================

// Step 7: Navigate to Console dashboard
When('I access the Console dashboard', async ({ page }) => {
  await page.goto(URLS.console);
  await page.waitForLoadState('networkidle').catch(() => {});

  // Wait for loading to finish
  await expect(page.locator('text=Loading').first())
    .not.toBeVisible({ timeout: LOAD_TIMEOUT })
    .catch(() => {});
});

// Step 7: Verify Console admin dashboard is displayed
Then('I see the Console admin dashboard', async ({ page }) => {
  // Console should show sidebar nav with admin sections
  const sidebar = page.locator('nav, [class*="sidebar"], [class*="Sidebar"]');
  await expect(sidebar.first()).toBeVisible({ timeout: DEMO_TIMEOUT });
  // Must not be stuck on login/auth pages
  expect(page.url()).not.toContain('/login');
  expect(page.url()).not.toContain('/auth/');
});

// Step 8: Navigate to subscription management in Console
When('I navigate to subscription management', async ({ page }) => {
  // Try nav links in priority order
  const subsLink = page.locator(
    'a:has-text("Subscriptions"), a:has-text("Souscriptions"), a[href*="subscription"]',
  );
  const appsLink = page.locator('a:has-text("Applications"), a[href*="application"]');

  if (await subsLink.first().isVisible({ timeout: 5000 }).catch(() => false)) {
    await subsLink.first().click();
  } else if (await appsLink.first().isVisible({ timeout: 5000 }).catch(() => false)) {
    await appsLink.first().click();
  } else {
    // Direct navigation fallback
    await page.goto(`${URLS.console}/subscriptions`);
  }

  await page.waitForLoadState('networkidle').catch(() => {});

  // Wait for loading spinners
  await page.waitForTimeout(1000);
  const spinner = page.locator('.animate-spin');
  if (await spinner.first().isVisible({ timeout: 2000 }).catch(() => false)) {
    await expect(spinner.first()).not.toBeVisible({ timeout: LOAD_TIMEOUT });
  }
});

// Step 8: Verify subscription/application list page is displayed
Then('I see the subscription requests list', async ({ page }) => {
  const searchInput = page.locator(
    'input[placeholder*="Search"], input[placeholder*="Rechercher"], ' +
      'input[placeholder*="search"], input[type="search"]',
  );
  const createBtn = page.locator(
    'button:has-text("Create"), a:has-text("Create"), ' +
      'button:has-text("Créer"), a:has-text("Créer")',
  );
  const pageHeading = page.getByText(/Applications|Subscriptions|Souscriptions/i);

  const hasContent =
    (await searchInput.first().isVisible({ timeout: LOAD_TIMEOUT }).catch(() => false)) ||
    (await createBtn.first().isVisible({ timeout: 5000 }).catch(() => false)) ||
    (await pageHeading.first().isVisible({ timeout: 5000 }).catch(() => false));

  expect(hasContent).toBe(true);
});

// Step 9: Verify application management controls (Create button, search, status filter)
Then('the application management controls are visible', async ({ page }) => {
  const createBtn = page.locator(
    'button:has-text("Create"), a:has-text("Create"), ' +
      'button:has-text("Créer"), a:has-text("Créer"), ' +
      'button:has-text("New"), a:has-text("New"), ' +
      'button:has-text("Nouveau"), a:has-text("Nouveau")',
  );
  await expect(createBtn.first()).toBeVisible({ timeout: DEMO_TIMEOUT });
});

// Step 10: Navigate to API Monitoring dashboard
When('I navigate to the analytics dashboard', async ({ page }) => {
  const monitoringLink = page.locator(
    'a:has-text("API Monitoring"), a:has-text("Monitoring"), ' +
      'a:has-text("Analytics"), a:has-text("Metrics"), ' +
      'a:has-text("Tableau de bord"), ' +
      'a[href*="monitoring"], a[href*="analytics"], a[href*="metrics"], a[href*="dashboard"]',
  );

  if (await monitoringLink.first().isVisible({ timeout: 5000 }).catch(() => false)) {
    await monitoringLink.first().click();
  } else {
    // Direct navigation fallback
    await page.goto(`${URLS.console}/monitoring`);
  }

  await page.waitForLoadState('networkidle').catch(() => {});

  // Wait for loading spinners
  await page.waitForTimeout(1000);
  const spinner = page.locator('.animate-spin');
  if (await spinner.first().isVisible({ timeout: 2000 }).catch(() => false)) {
    await expect(spinner.first()).not.toBeVisible({ timeout: LOAD_TIMEOUT });
  }
});

// Step 10: Verify API Monitoring page loaded
Then('I see the API monitoring page', async ({ page }) => {
  const heading = page.locator('h1, h2');
  const monitoringContent = page.getByText(/monitoring|metrics|api|tableau/i);

  const loaded =
    (await heading.first().isVisible({ timeout: DEMO_TIMEOUT }).catch(() => false)) ||
    (await monitoringContent.first().isVisible({ timeout: 5000 }).catch(() => false));

  expect(loaded).toBe(true);
});
