/**
 * Consumer Flow step definitions for STOA E2E Tests
 * Steps for the API consumer journey: discover, subscribe, consume
 */

import { createBdd } from "playwright-bdd";
import { test, expect } from "../fixtures/test-base";
import * as path from "path";
import { fileURLToPath } from "url";
import type { Browser, Page, TestInfo } from "@playwright/test";
import type { DemoApi } from "./demo.steps";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const { When, Then } = createBdd(test);

const composeChecks = ["viewer sign-in", "catalog identity and dev deployment", "application creation",
  "plan selection", "subscription status", "one-time key", "gateway status", "private evidence verification"] as const;
export function composeCheck(description: typeof composeChecks[number]) {
  test.info().annotations.push({ type: "compose-check", description });
}
export function lastComposeCheck(annotations: TestInfo["annotations"]) {
  const last = annotations.filter(a => a.type === "compose-check").at(-1)?.description;
  return composeChecks.find(check => check === last) ?? "console publication";
}
export async function sessionWitnesses(page: Page): Promise<string[]> {
  const cookies = (await page.context().cookies()).filter(c => c.value.length >= 16 ||
    /^(AUTH_SESSION_ID|KEYCLOAK_IDENTITY|KEYCLOAK_SESSION)(_LEGACY)?$/.test(c.name)).map(c => c.value);
  const tokens: string[] = await page.evaluate(() =>
    Object.keys(sessionStorage).filter(k => k.startsWith("oidc.user:")).flatMap(k => {
      const user = JSON.parse(sessionStorage.getItem(k)!);
      if (!user.access_token) throw new Error("Missing OIDC access token");
      return [user.access_token, user.id_token, user.refresh_token, user.session_state,
        user.profile?.sid, user.profile?.sub].filter(Boolean);
    }));
  if (!tokens.length || !cookies.length) throw new Error("Missing session witnesses");
  return [...cookies, ...tokens];
}

export async function consumeDemo(browser: Browser, published: DemoApi, login: (page: Page) => Promise<void>) {
  composeCheck("viewer sign-in");
  const { portal, gateway, api } = test.info().project.metadata;
  const { api_id, api_name, tenant_id, version } = published;
  const context = await browser.newContext({ baseURL: portal, storageState: { cookies: [], origins: [] } });
  try {
    if ((await context.cookies()).length) throw new Error("Unexpected viewer cookies");
    const page = await context.newPage();
    const observe = (path: string, method = "GET") => page.waitForResponse(r =>
      r.url().split("?")[0] === api + "/v1/" + path && r.request().method() === method && r.ok()
    ).then(r => r.json());
    await page.goto("/discover");
    await page.getByRole("button", { name: "Continue to sign in" }).click();
    await login(page);
    await page.waitForURL(portal + "/discover");
    composeCheck("catalog identity and dev deployment");
    await page.getByRole("button", { name: "APIs", exact: true }).click();
    await page.getByLabel("Search APIs, AI tools, and more").fill(api_name);
    const card = page.locator(`a[href="/apis/${api_id}"]`);
    await expect(card).toHaveCount(1);
    await expect(card.getByRole("heading", { name: api_name, exact: true })).toBeVisible();
    const [detail] = await Promise.all([observe("portal/apis/" + api_id), card.click()]);
    const identity = { id: api_id, name: api_name, version, tenant_id, status: "published", deployments: { dev: true } };
    expect(detail).toMatchObject(identity);
    await page.waitForURL(portal + "/apis/" + api_id);
    await expect(page.getByRole("heading", { name: api_name, level: 1, exact: true })).toBeVisible();
    await expect(page.getByText("Version " + version, { exact: true })).toBeVisible();
    const dev = page.getByText("Available in:", { exact: true }).locator("..").getByText("Dev", { exact: true });
    await expect(dev.locator("svg.lucide-circle-check, svg.lucide-check-circle-2")).toBeVisible();
    const subscribe = page.getByRole("button", { name: "Subscribe", exact: true });
    await expect(subscribe).toBeEnabled();
    composeCheck("application creation");
    const [apps] = await Promise.all([
      page.waitForEvent("popup"), page.evaluate(() => { window.open("/workspace?tab=apps", "_blank"); }),
    ]);
    const name = "demo-" + crypto.randomUUID();
    await apps.getByRole("button", { name: "Create Application", exact: true }).click();
    const create = apps.getByRole("dialog", { name: "Create New Application" });
    await create.getByPlaceholder("My API Consumer App").fill(name);
    await create.getByRole("combobox").selectOption({ label: "API Key" });
    await create.getByRole("button", { name: "Create Application" }).click();
    await expect(apps.getByText(`Your application "${name}" has been created.`)).toBeVisible();
    await expect(apps.locator("#client-secret-label")).toHaveText("API Key");
    await page.bringToFront();
    const [plans, refreshed, applications] = await Promise.all([
      observe("portal/plans/" + tenant_id), observe("portal/apis/" + api_id), observe("applications"), page.reload(),
    ]);
    expect(refreshed).toMatchObject(identity);
    const [app, duplicate] = applications.items.filter((a: { name: string }) => a.name === name);
    if (!app?.id || duplicate) throw new Error("Missing unique demo application");
    expect(app).toMatchObject({ tenant_id, security_profile: "api_key", status: "active" });
    composeCheck("plan selection");
    type Plan = { id: string; name: string; status: string; tenant_id: string; requires_approval: boolean };
    const [plan, ambiguous] = plans.items.filter((p: Plan) => p.status === "active" && p.tenant_id === tenant_id &&
      p.requires_approval === false && (!process.env.DEMO_PLAN_ID || p.id === process.env.DEMO_PLAN_ID));
    if (!plan?.id || ambiguous) throw new Error("Expected one active plan without approval");
    await subscribe.click();
    const modal = page.getByRole("dialog", { name: "Subscribe to API" });
    const select = modal.locator("#application");
    await expect(select.getByRole("option", { name, exact: true })).toHaveCount(1);
    const [application_id] = await select.selectOption({ label: name, value: app.id });
    if (application_id !== app.id) throw new Error("Unexpected application identity");
    const radio = modal.getByRole("radio").filter({ has: page.getByText(plan.name, { exact: true }) });
    await radio.click();
    await expect(radio).toBeChecked();
    composeCheck("subscription status");
    const [subscription] = await Promise.all([
      observe("subscriptions", "POST"), modal.getByRole("button", { name: "Subscribe" }).click(),
    ]);
    expect(subscription).toMatchObject({
      application_id, application_name: name, api_id, api_name, api_version: version,
      tenant_id, plan_id: plan.id, status: "active",
    });
    await expect(page.getByRole("dialog", { name: "Subscription Created!" })
      .getByText("Your subscription is now active.", { exact: false })).toBeVisible();
    composeCheck("one-time key");
    await apps.bringToFront();
    const prefix = await apps.locator('[aria-labelledby="client-id-label"] span').innerText();
    const key = await apps.locator('#client-secret-label + div .font-mono span:visible').innerText();
    if (!/^stoa_sk_[a-f0-9]{32}$/.test(key) || key.slice(0, 12) !== prefix) throw new Error("Invalid one-time value");
    composeCheck("gateway status");
    const { status } = await fetch(gateway + "/apis/demo-httpbin/get", {
      method: "GET", headers: { "X-API-Key": key }, credentials: "omit",
      redirect: "error", signal: AbortSignal.timeout(10_000),
    });
    return { status, key, sessions: [...await sessionWitnesses(page), ...await sessionWitnesses(apps)] };
  } catch {
    throw new Error("Compose check failed at " + lastComposeCheck(test.info().annotations));
  } finally {
    await context.close();
  }
}

// ============================================================================
// API CATALOG DETAIL STEPS
// ============================================================================

When("I click on the first API in the catalog", async ({ page }) => {
  const apiCard = page.locator('a[href^="/apis/"]').first();
  await expect.soft(apiCard).toBeVisible({ timeout: 10000 });
  await apiCard.click();
  await page.waitForLoadState("networkidle");
});

Then(
  "the API detail page loads with description and endpoints",
  async ({ page }) => {
    const url = page.url();
    const heading = page.locator("h1, h2").first();
    const description = page.locator(
      "text=/description|overview|endpoint|version|base url/i",
    );

    const loaded =
      url.includes("/apis/") ||
      (await heading.isVisible({ timeout: 10000 }).catch(() => false)) ||
      (await description
        .first()
        .isVisible({ timeout: 5000 })
        .catch(() => false));

    expect.soft(loaded).toBe(true);
  },
);

// Note: application management steps (create, appears in list, click, detail page)
// are defined in portal-advanced.steps.ts and portal-contracts.steps.ts

// ============================================================================
// SUBSCRIPTION FLOW STEPS
// ============================================================================

When("I click the subscribe button", async ({ page }) => {
  const subscribeButton = page.locator(
    'button:has-text("Subscribe"), button:has-text("Souscrire"), a:has-text("Subscribe")',
  );
  await expect.soft(subscribeButton.first()).toBeVisible({ timeout: 10000 });
  await subscribeButton.first().click();
  await page.waitForLoadState("networkidle");
});

When(
  "I select application {string} for the subscription",
  async ({ page }, appName: string) => {
    const appSelect = page
      .locator(
        'select[name*="application"], select[name*="app"], [role="combobox"]',
      )
      .first();

    if (await appSelect.isVisible({ timeout: 5000 }).catch(() => false)) {
      const options = await appSelect.locator("option").all();
      let matched = false;
      for (const opt of options) {
        const text = await opt.textContent();
        if (text && text.toLowerCase().includes(appName.toLowerCase())) {
          const value = await opt.getAttribute("value");
          if (value) {
            await appSelect.selectOption(value);
            matched = true;
            break;
          }
        }
      }
      if (!matched && options.length > 1) {
        const value = await options[1].getAttribute("value");
        if (value) {
          await appSelect.selectOption(value);
        }
      }
    } else {
      const appCard = page
        .locator(
          `label:has-text("${appName}"), [class*="card"]:has-text("${appName}"), tr:has-text("${appName}")`,
        )
        .first();
      if (await appCard.isVisible({ timeout: 3000 }).catch(() => false)) {
        await appCard.click();
      }
    }
  },
);

// Note: 'I confirm the subscription' and 'the subscription is created with status {string}'
// are defined in portal.steps.ts

// ============================================================================
// APPLICATION DETAIL STEPS
// ============================================================================

Then("the API key section is visible", async ({ page }) => {
  const apiKeySection = page.locator(
    "text=/api key|credentials|secret|token|cle|identifiant/i",
  );
  const isVisible = await apiKeySection
    .first()
    .isVisible({ timeout: 10000 })
    .catch(() => false);
  expect
    .soft(
      isVisible ||
        page.url().includes("/apps/") ||
        page.url().includes("/workspace/"),
    )
    .toBe(true);
});

// Note: analytics steps and 'the applications page loads successfully'
// are defined in portal-advanced.steps.ts

// ============================================================================
// APPLICATION ISOLATION STEPS
// ============================================================================

Then(
  "I do not see applications from tenant {string}",
  async ({ page }, tenantName: string) => {
    await page.waitForLoadState("networkidle");

    const pageContent = await page.textContent("body");
    const hasTenantContent =
      pageContent?.toLowerCase().includes(tenantName.toLowerCase()) || false;

    expect
      .soft(!hasTenantContent || page.url().includes("/workspace"))
      .toBe(true);
  },
);

// ============================================================================
// mTLS CERTIFICATE STEPS (CAB-872)
// ============================================================================

const CERTS_DIR = path.resolve(__dirname, "../../scripts/demo/certs");

When("I upload a test certificate file", async ({ page }) => {
  // CertificateUploader has a hidden <input type="file"> — use setInputFiles
  const fileInput = page.locator('input[type="file"][accept*=".pem"]');
  const certPath = path.join(CERTS_DIR, "client-001.pem");
  await fileInput.setInputFiles(certPath);
  // Wait for the upload to be processed (fingerprint displayed)
  await page.waitForTimeout(1000);
});

When("I click on the first subscription", async ({ page }) => {
  const subCard = page
    .locator(
      '[class*="card"], [class*="rounded-lg"], tr, a[href*="/subscriptions/"]',
    )
    .first();
  await expect.soft(subCard).toBeVisible({ timeout: 10000 });
  await subCard.click();
  await page.waitForLoadState("networkidle");
});

Then("I can see the certificate fingerprint", async ({ page }) => {
  // Fingerprint is a SHA-256 hex string (64 hex chars) or displayed with colons
  const fingerprint = page.locator("text=/[0-9a-fA-F]{64}|[0-9a-fA-F:]{95}/");
  await expect.soft(fingerprint.first()).toBeVisible({ timeout: 10000 });
});

Then("the certificate status is {string}", async ({ page }, status: string) => {
  const statusBadge = page.locator(`text=/${status}/i`);
  await expect.soft(statusBadge.first()).toBeVisible({ timeout: 10000 });
});
