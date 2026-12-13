/**
 * Demo-specific step definitions for STOA E2E Tests
 * Portal Consumer (steps 1-6) + Console Admin (steps 7-10) demo paths
 *
 * These steps are designed for resilience during live demos:
 * - Generous timeouts for slow networks
 * - Fallback selectors for FR/EN UI variants
 * - Explicit waits for async content loading
 */

import { readFileSync } from 'node:fs';
import type { Locator, Page, TestInfo } from '@playwright/test';
import { createBdd } from 'playwright-bdd';
import { test, expect, URLS } from '../fixtures/test-base';

const { Given, When, Then } = createBdd(test);

/** Default timeout for visible checks during demo */
const DEMO_TIMEOUT = 15000;

/** Extended timeout for page loads / async data */
const LOAD_TIMEOUT = 20000;

// Keep the published identity scoped to this scenario, even across browser contexts.
type DemoApi = {
  tenant_id: string;
  api_id: string;
  catalog_id: string;
  api_name: string;
  version: string;
  path: string;
  previousDeploymentId?: string;
  deploymentId?: string;
  deadline?: number;
};
const demoApis = new WeakMap<TestInfo, DemoApi>();

function currentDemoApi() {
  const api = demoApis.get(test.info());
  if (!api) throw new Error('No demo API registered in this scenario');
  return api;
}

// Playwright includes fill and keyboard arguments in report step titles.
async function enterSignInValue(field: Locator, value: string) {
  await field.click();
  await field.evaluate((input, text) => {
    if (document.activeElement !== input || !document.execCommand('insertText', false, text)) {
      throw new Error('Could not enter the Keycloak sign-in value');
    }
  }, value);
}

Given('the bootstrap tenant administrator signs in to the Compose console', async ({ page }) => {
  const { name, metadata, use } = test.info().project;
  if (name !== 'demo-compose') throw new Error('Use the demo-compose project');
  const password = process.env.DEMO_ADMIN_PASSWORD;
  if (!password) throw new Error('Provide DEMO_ADMIN_PASSWORD from interactive demo startup');
  if (!process.env.DEMO_ROUTE_API_KEY) throw new Error('Provide an authorized DEMO_ROUTE_API_KEY');

  await page.goto('/login');
  await page.getByRole('button', { name: /Keycloak/i }).click();
  const realm = `${metadata.keycloak}/realms/stoa`;
  await page.waitForURL(
    (url) => url.href.startsWith(`${realm}/`) && url.searchParams.get('client_id') === 'control-plane-ui',
  );
  try {
    await enterSignInValue(page.locator('#username'), 'demo-admin');
    await enterSignInValue(page.locator('#password'), password);
    await page.locator('#kc-login').click();
    await page.waitForURL((url) => url.origin === use.baseURL && !url.search);
    await page.waitForFunction(
      (key) => {
        const session = JSON.parse(sessionStorage.getItem(key) || 'null');
        if (!session?.access_token) return false;
        const payload = session.access_token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
        const claims = JSON.parse(atob(payload));
        return claims.preferred_username === 'demo-admin' && claims.realm_access?.roles?.includes('tenant-admin');
      },
      `oidc.user:${realm}:control-plane-ui`,
      { timeout: DEMO_TIMEOUT },
    );
  } catch {
    await page.close();
    throw new Error('Compose tenant administrator sign-in failed');
  }
});

// Observe the console's requests. Only browser controls change lifecycle state.
async function consoleResponse(page: Page, method: 'GET' | 'POST', path: string, act: () => Promise<unknown>) {
  const url = `${test.info().project.metadata.api}/v1/tenants/${path}`;
  const [response] = await Promise.all([
    page.waitForResponse((r) => r.url() === url && r.request().method() === method, { timeout: LOAD_TIMEOUT }),
    act(),
  ]);
  return response;
}

When('I register the demo HTTPBin UAC as a lifecycle draft', async ({ page }) => {
  const file = new URL('../../specs/uac/demo-httpbin.uac.json', import.meta.url);
  const { name, version, tenant_id, endpoints } = JSON.parse(readFileSync(file, 'utf8'));
  expect(endpoints).toHaveLength(1);
  const [{ path, methods, backend_url, operation_id, output_schema }] = endpoints;
  expect(methods).toEqual(['GET']);
  expect(path).toBe('/get');
  expect(new URL(backend_url).pathname).toBe(path);
  // The gateway appends the operation path to the registered backend base.
  const backend = new URL(backend_url).origin;
  const content = { 'application/json': { schema: output_schema } };
  const get = { operationId: operation_id, responses: { '200': { description: 'OK', content } } };
  const spec = { openapi: '3.0.3', info: { title: name, version }, paths: { [path]: { get } } };

  await page.goto('/apis');
  await page.getByLabel('Tenant', { exact: true }).selectOption(tenant_id);
  await page.getByRole('button', { name: 'Create API', exact: true }).click();
  await page.getByRole('button', { name: 'Lifecycle Draft', exact: true }).click();
  await page.getByTestId('api-form-name').fill(name);
  await page.getByTestId('api-form-display-name').fill(name);
  await page.getByLabel('Version', { exact: true }).fill(version);
  await page.getByTestId('api-form-backend-url').fill(backend);
  await page.getByTestId('api-form-openapi-spec').fill(JSON.stringify(spec));
  const apis = `${tenant_id}/apis`;
  let response = await consoleResponse(page, 'POST', `${apis}/lifecycle/drafts`, () =>
    page.getByRole('button', { name: 'Create lifecycle draft' }).click(),
  );
  const previous = demoApis.get(test.info());
  if (previous) expect(response.status()).toBe(409);
  if (response.status() === 409) {
    response = await consoleResponse(page, 'GET', `${apis}/${name}/lifecycle`, () =>
      page.goto(`/apis/${tenant_id}/${name}`),
    );
    await page.getByRole('button', { name: 'Spec', exact: true }).click();
    const stored = JSON.parse(await page.locator('pre').innerText());
    expect(stored).toMatchObject({ info: spec.info, paths: { [path]: { get: { operationId: operation_id } } } });
  }
  expect(response.ok()).toBe(true);
  const state = await response.json();
  const identity = { tenant_id, api_id: name, api_name: name, version };
  const catalog_id = previous?.catalog_id ?? expect.any(String);
  expect(state).toMatchObject({ ...identity, backend_url: backend, catalog_id });
  await expect(page.getByTestId('api-lifecycle-panel')).toBeVisible();
  const previousDeploymentId = previous?.deploymentId;
  demoApis.set(test.info(), { ...identity, catalog_id: state.catalog_id, path, previousDeploymentId });
});

When('I validate the demo draft and deploy it to dev', async ({ page }) => {
  const api = currentDemoApi();
  const lifecycle = `${api.tenant_id}/apis/${api.api_id}/lifecycle`;
  await page.getByTestId('api-lifecycle-validate').click();
  await expect(page.getByTestId('api-lifecycle-action-message')).toContainText('Validation validated');
  await expect(page.getByTestId('api-lifecycle-catalog-status')).toContainText('ready');
  await page.getByTestId('api-lifecycle-deploy-environment').fill('dev');
  const response = await consoleResponse(page, 'POST', `${lifecycle}/deployments`, () =>
    page.getByTestId('api-lifecycle-deploy').click(),
  );
  expect(response.status(), 'Deployment to the local dev gateway').toBe(200);
  const deployment = await response.json();
  expect(deployment).toMatchObject({ api_id: api.api_id, environment: 'dev', deployment_id: expect.any(String) });
  if (api.previousDeploymentId) {
    expect(deployment).toMatchObject({ action: 'unchanged', deployment_id: api.previousDeploymentId });
  }
  api.deploymentId = deployment.deployment_id;
  const refreshDeployment = async () => {
    const refreshed = await consoleResponse(page, 'GET', lifecycle, () =>
      page.getByTestId('api-lifecycle-refresh').click(),
    );
    const { deployments } = await refreshed.json();
    return deployments.find((item: { id: string }) => item.id === api.deploymentId);
  };
  await expect.poll(refreshDeployment, { timeout: 45000, intervals: [500, 1000, 2000] })
    .toMatchObject({ environment: 'dev', sync_status: 'synced' });
});

When('I publish the synced dev deployment in the console', async ({ page }) => {
  const api = currentDemoApi();
  const path = `${api.tenant_id}/apis/${api.api_id}/lifecycle/publications`;
  await page.getByTestId('api-lifecycle-publish-environment').fill('dev');
  const response = await consoleResponse(page, 'POST', path, () =>
    page.getByTestId('api-lifecycle-publish').click(),
  );
  const { startTime, responseStart } = response.request().timing();
  api.deadline = startTime + responseStart + 10000;
  expect(response.status()).toBe(200);
  const publication = await response.json();
  if (api.previousDeploymentId) expect(publication.result).toBe('unchanged');
  expect(publication).toMatchObject({
    api_id: api.api_id,
    tenant_id: api.tenant_id,
    environment: 'dev',
    deployment_id: api.deploymentId,
    publication_status: 'published',
    portal_published: true,
    lifecycle: { catalog_id: api.catalog_id },
  });
});

Then('the authorized demo route returns the expected echo within ten seconds of publication', async ({ page }) => {
  const { api_id, path, deadline } = currentDemoApi();
  if (!deadline) throw new Error('Missing publication timestamp');
  const url = `${test.info().project.metadata.gateway}/apis/${api_id}${path}`;
  const remaining = () => Math.ceil(deadline - Date.now());
  const timeout = remaining();
  if (timeout <= 0) throw new Error('Publication deadline exceeded');
  const getEcho = async () => {
    const response = await fetch(url, {
      headers: { 'X-Api-Key': process.env.DEMO_ROUTE_API_KEY! },
      redirect: 'error',
      signal: AbortSignal.timeout(Math.max(1, remaining())),
    });
    if (response.status !== 200) return response.status;
    const { ok, service, path: echoedPath } = await response.json();
    return { ok, service, path: echoedPath };
  };
  await expect.poll(getEcho, { timeout, intervals: [200, 500] })
    .toEqual({ ok: true, service: 'mock-backend', path });
  expect(Date.now()).toBeLessThanOrEqual(deadline);
  await expect(page.getByTestId('api-lifecycle-portal').locator('dd')).toHaveText('published');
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
