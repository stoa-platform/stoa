/**
 * Shared login helper for audit tests (CAB-1970).
 * Uses Keycloak DOM IDs (#username, #password, #kc-login) — proven pattern from local-deploy.spec.ts.
 */
import type { Page } from '@playwright/test';

const CONSOLE_URL = process.env.STOA_CONSOLE_URL || 'http://localhost:3000';
const PARZIVAL_USER = process.env.PARZIVAL_USER || 'parzival';
const keycloak = new URL(process.env.KEYCLOAK_URL || 'http://localhost:8080');
const realm = process.env.KEYCLOAK_REALM || 'stoa';
const consoleClient = process.env.STOA_KC_CLIENT_ID || 'control-plane-ui';
const realmPath = keycloak.pathname.replace(/\/+$/, '') + '/realms/' + realm;
const sessionKey = 'oidc.user:' + keycloak.origin + realmPath + ':' + consoleClient;

// Detect a real Console session, including silent SSO, without exporting a token.
async function waitForConsole(page: Page, step: 'initial' | 'redirect' | 'submitted') {
  const state = await page.waitForFunction(
    ({ origin, key, step }) => {
      if (location.origin === origin) {
        const raw = sessionStorage.getItem(key);
        if (raw) {
          const user = JSON.parse(raw);
          if (user?.access_token && user.expires_at > Date.now() / 1000) return 'signed-in';
        }
        if (
          step === 'initial' &&
          Array.from(document.querySelectorAll('button')).some(
            (b) => b.textContent?.trim() === 'Login with Keycloak' && b.getClientRects().length
          )
        )
          return 'login';
      }
      if (document.querySelector('#kc-login')) {
        if (step !== 'submitted' && document.querySelector('#username')) return 'form';
        if (document.querySelector('#input-error, .alert-error, [aria-invalid="true"]'))
          return 'rejected';
      }
      return false;
    },
    { origin: new URL(CONSOLE_URL).origin, key: sessionKey, step },
    { timeout: 15_000 }
  );
  const result = await state.jsonValue();
  if (!result || result === 'rejected')
    throw new Error('Keycloak did not establish a Console session');
  return result;
}

export async function loginToConsole(page: Page): Promise<void> {
  await page.goto(CONSOLE_URL);
  let state = await waitForConsole(page, 'initial');
  if (state === 'login') {
    await page.getByRole('button', { name: 'Login with Keycloak' }).click();
    state = await waitForConsole(page, 'redirect');
  }
  if (state === 'signed-in') return;

  const url = new URL(page.url());
  if (url.origin !== keycloak.origin || !url.pathname.startsWith(realmPath + '/')) {
    throw new Error('Unexpected Keycloak origin or realm');
  }
  const password = process.env.PARZIVAL_PASSWORD;
  if (!password) throw new Error('PARZIVAL_PASSWORD env var is required');
  await page.locator('#username').fill(PARZIVAL_USER);
  await page.locator('#password').fill(password);
  await page.locator('#kc-login').click();
  await waitForConsole(page, 'submitted');
}

export async function loginAndGetToken(page: Page): Promise<string> {
  await loginToConsole(page);
  const token = await page.evaluate(
    (k) => JSON.parse(sessionStorage.getItem(k) || '{}').access_token,
    sessionKey
  );
  if (!token) throw new Error('Console session ended before the API request');
  return token;
}
