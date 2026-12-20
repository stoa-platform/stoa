/**
 * CAB-1039 — Diagnostic: Why does viewer role get Access Denied on /apis?
 *
 * This script captures JWT claims, network errors, page state, and direct API
 * responses to pinpoint whether the block is frontend or backend.
 */

import { chromium } from '@playwright/test';
import * as fs from 'fs';
import * as path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const DIAG_DIR = path.join(__dirname, '..', 'test-results', 'diagnostic');
const SCREENSHOTS_DIR = path.join(DIAG_DIR, 'screenshots');

const PORTAL_URL = process.env.STOA_PORTAL_URL || 'https://portal.gostoa.dev';
const ALEX_USER = process.env.ALEX_USER || 'alex';
const ALEX_PASSWORD = process.env.ALEX_PASSWORD || 'demo';

// Ensure directories
fs.mkdirSync(DIAG_DIR, { recursive: true });
fs.mkdirSync(SCREENSHOTS_DIR, { recursive: true });

// Clear previous errors file
if (fs.existsSync(path.join(DIAG_DIR, 'errors.jsonl'))) {
  fs.unlinkSync(path.join(DIAG_DIR, 'errors.jsonl'));
}

interface NetworkError {
  timestamp: string;
  url: string;
  status: number;
  statusText: string;
  responseHeaders: Record<string, string>;
  responseBody: string;
  wwwAuthenticate: string | null;
  xError: string | null;
}

interface JwtDiag {
  timestamp: string;
  requestUrl: string;
  jwt: {
    header: Record<string, any>;
    claims: Record<string, any>;
    full_payload: Record<string, any>;
  };
}

const errors: NetworkError[] = [];
let jwtDiag: JwtDiag | null = null;

async function run() {
  console.log('Phase 1: Diagnostic setup');

  const browser = await chromium.launch({ headless: true });

  // Phase 1: Create context with HAR recording + interceptors
  const context = await browser.newContext({
    recordHar: { path: path.join(DIAG_DIR, 'network.har') },
    ignoreHTTPSErrors: true,
  });
  const page = await context.newPage();

  // === NETWORK INTERCEPTOR ===
  page.on('response', async (response) => {
    const url = response.url();
    const status = response.status();

    if (status >= 400) {
      const headers = response.headers();
      let body = '';
      try { body = await response.text(); } catch { body = '[unreadable]'; }

      const diagnostic: NetworkError = {
        timestamp: new Date().toISOString(),
        url,
        status,
        statusText: response.statusText(),
        responseHeaders: headers,
        responseBody: body,
        wwwAuthenticate: headers['www-authenticate'] || null,
        xError: headers['x-error'] || headers['x-stoa-error'] || null,
      };

      errors.push(diagnostic);
      fs.appendFileSync(
        path.join(DIAG_DIR, 'errors.jsonl'),
        JSON.stringify(diagnostic) + '\n',
      );
      console.error(`Network error (${status})`);
    }
  });

  // === JWT INTERCEPTOR ===
  page.on('request', (request) => {
    const authHeader = request.headers()['authorization'];
    if (authHeader && authHeader.startsWith('Bearer ')) {
      const token = authHeader.split(' ')[1];
      const parts = token.split('.');
      if (parts.length === 3) {
        try {
          const header = JSON.parse(Buffer.from(parts[0], 'base64url').toString());
          const payload = JSON.parse(Buffer.from(parts[1], 'base64url').toString());

          jwtDiag = {
            timestamp: new Date().toISOString(),
            requestUrl: request.url(),
            jwt: {
              header: {
                alg: header.alg,
                typ: header.typ,
                kid: header.kid,
              },
              claims: {
                sub: payload.sub,
                aud: payload.aud,
                iss: payload.iss,
                exp: payload.exp,
                iat: payload.iat,
                azp: payload.azp,
                scope: payload.scope,
                preferred_username: payload.preferred_username,
                email: payload.email,
                realm_access: payload.realm_access,
                resource_access: payload.resource_access,
                tenant_id: payload.tenant_id || payload.stoa_tenant || null,
                groups: payload.groups || null,
              },
              full_payload: payload,
            },
          };

          fs.writeFileSync(
            path.join(DIAG_DIR, 'jwt-decoded.json'),
            JSON.stringify(jwtDiag, null, 2),
          );
          console.log('JWT captured');
        } catch {
          console.error('JWT decode failed');
        }
      }
    }
  });

  // Phase 2: Login + navigate to /apis
  console.log('Phase 2: Login');

  // Step 1: Navigate to Portal
  await page.goto(PORTAL_URL);
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, '01-portal-home.png'), fullPage: true });

  // Step 2: Click login button if visible
  const loginButton = page.locator(
    'button:has-text("Sign in"), button:has-text("Login"), button:has-text("Se connecter"), a:has-text("Sign in"), button:has-text("Sign in with SSO")'
  );
  if (await loginButton.first().isVisible({ timeout: 5000 }).catch(() => false)) {
    await loginButton.first().click();
    console.log('Clicked login button');
  }

  // Step 3: Wait for Keycloak form
  await page.waitForSelector('#username', { timeout: 30000 });
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, '02-keycloak-login.png'), fullPage: true });

  // Step 4: Fill and submit
  await page.locator('#username').fill(ALEX_USER);
  await page.locator('#password').fill(ALEX_PASSWORD);
  await page.locator('#kc-login').click();

  // Step 5: Wait for redirect back to Portal
  await page.waitForURL(
    url => !url.hostname.includes('auth.'),
    { timeout: 30000 },
  );
  await page.waitForLoadState('networkidle');
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, '03-post-login.png'), fullPage: true });

  // Step 6: Capture session cookies (metadata only)
  const cookies = await context.cookies();
  const sessionCookies = cookies.filter(c =>
    c.name.includes('session') ||
    c.name.includes('token') ||
    c.name.includes('auth') ||
    c.name.includes('KC_') ||
    c.name.includes('KEYCLOAK')
  );
  fs.writeFileSync(
    path.join(DIAG_DIR, 'session-cookies.json'),
    JSON.stringify(sessionCookies.map(c => ({
      name: c.name,
      domain: c.domain,
      path: c.path,
      httpOnly: c.httpOnly,
      secure: c.secure,
      sameSite: c.sameSite,
    })), null, 2),
  );

  // Step 7: Capture localStorage contents (token storage)
  const localStorageData = await page.evaluate(() => {
    const data: Record<string, string> = {};
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key) {
        const val = localStorage.getItem(key) || '';
        // Only store key names and first 50 chars for security
        data[key] = val.length > 50 ? val.substring(0, 50) + '...[truncated]' : val;
      }
    }
    return data;
  });
  fs.writeFileSync(
    path.join(DIAG_DIR, 'localStorage-keys.json'),
    JSON.stringify(localStorageData, null, 2),
  );

  // Step 8: THE CRITICAL MOMENT — Navigate to /apis
  console.log('Phase 2: Catalog navigation');

  // Clear errors before navigation to capture only /apis-related errors
  const errorsBeforeApis = errors.length;

  await page.goto(`${PORTAL_URL}/apis`);
  await page.waitForLoadState('networkidle');
  await page.waitForTimeout(3000);
  await page.screenshot({ path: path.join(SCREENSHOTS_DIR, '04-apis-result.png'), fullPage: true });

  // Step 9: Capture page state
  const pageTitle = await page.title();
  const pageUrl = page.url();
  const pageContent = await page.textContent('body') || '';

  const pageState = {
    finalUrl: pageUrl,
    title: pageTitle,
    wasRedirected: !pageUrl.includes('/apis'),
    redirectedTo: pageUrl,
    bodyContains: {
      accessDenied: pageContent.toLowerCase().includes('access denied'),
      forbidden: pageContent.toLowerCase().includes('forbidden'),
      unauthorized: pageContent.toLowerCase().includes('unauthorized'),
      error: pageContent.toLowerCase().includes('error'),
      permission: pageContent.toLowerCase().includes('permission'),
      catalogue: pageContent.toLowerCase().includes('catalog') || pageContent.toLowerCase().includes('catalogue'),
    },
    // Capture visible user info from the page
    visibleUserInfo: await page.evaluate(() => {
      const body = document.body.innerText;
      const emailMatch = body.match(/[\w.-]+@[\w.-]+\.\w+/);
      const roleMatch = body.match(/Roles?:\s*([^\n]+)/i);
      return {
        email: emailMatch?.[0] || null,
        roles: roleMatch?.[1]?.trim() || null,
      };
    }),
    bodySnippet: pageContent.substring(0, 2000),
  };

  fs.writeFileSync(
    path.join(DIAG_DIR, 'page-state.json'),
    JSON.stringify(pageState, null, 2),
  );
  console.log(`Access denied: ${pageState.bodyContains.accessDenied}`);

  // Capture the HTML for selector analysis
  const html = await page.content();
  fs.writeFileSync(path.join(DIAG_DIR, 'page-apis.html'), html);

  // Phase 3: Direct API test (bypass Portal UI)
  console.log('Phase 3: Direct API checks');

  // Try to extract token from various storage locations
  const tokenInfo = await page.evaluate(() => {
    const result: Record<string, any> = {};

    // Check localStorage
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (key && (key.includes('token') || key.includes('auth') || key.includes('oidc') || key.includes('keycloak'))) {
        const val = localStorage.getItem(key) || '';
        result[`localStorage.${key}`] = val.length > 20 ? 'present (' + val.length + ' chars)' : val;
        // If it looks like a JWT, extract it
        if (val.includes('eyJ')) {
          const jwtMatch = val.match(/eyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+/);
          if (jwtMatch) {
            result['_extractedToken'] = jwtMatch[0];
          }
        }
        // Try parsing as JSON (Keycloak stores tokens in JSON objects)
        try {
          const parsed = JSON.parse(val);
          if (parsed.access_token) {
            result['_extractedToken'] = parsed.access_token;
          } else if (parsed.token) {
            result['_extractedToken'] = parsed.token;
          }
        } catch {}
      }
    }

    // Check sessionStorage
    for (let i = 0; i < sessionStorage.length; i++) {
      const key = sessionStorage.key(i);
      if (key) {
        const val = sessionStorage.getItem(key) || '';
        result[`sessionStorage.${key}`] = val.length > 20 ? 'present (' + val.length + ' chars)' : val;
        try {
          const parsed = JSON.parse(val);
          if (parsed.access_token) {
            result['_extractedToken'] = parsed.access_token;
          }
        } catch {}
      }
    }

    return result;
  });

  fs.writeFileSync(
    path.join(DIAG_DIR, 'token-storage.json'),
    JSON.stringify(tokenInfo, null, 2),
  );

  const extractedToken = tokenInfo['_extractedToken'];

  if (extractedToken) {
    console.log('Token present');

    // Decode the token for the report
    try {
      const parts = extractedToken.split('.');
      const payload = JSON.parse(Buffer.from(parts[1], 'base64url').toString());
      jwtDiag = {
        timestamp: new Date().toISOString(),
        requestUrl: 'extracted-from-storage',
        jwt: {
          header: JSON.parse(Buffer.from(parts[0], 'base64url').toString()),
          claims: {
            sub: payload.sub,
            aud: payload.aud,
            iss: payload.iss,
            exp: payload.exp,
            iat: payload.iat,
            azp: payload.azp,
            scope: payload.scope,
            preferred_username: payload.preferred_username,
            email: payload.email,
            realm_access: payload.realm_access,
            resource_access: payload.resource_access,
            tenant_id: payload.tenant_id || payload.stoa_tenant || null,
            groups: payload.groups || null,
          },
          full_payload: payload,
        },
      };
      fs.writeFileSync(
        path.join(DIAG_DIR, 'jwt-decoded.json'),
        JSON.stringify(jwtDiag, null, 2),
      );
      console.log('Stored JWT decoded');
    } catch {
      console.error('Stored JWT decode failed');
    }

    // Direct API calls to test backend
    const endpoints = [
      '/v1/portal/apis',
      '/v1/apis',
      '/apis',
      '/health',
    ];

    for (const [index, endpoint] of endpoints.entries()) {
      try {
        const apiUrl = `${process.env.STOA_GATEWAY_URL || 'https://mcp.gostoa.dev'}${endpoint}`;
        const response = await page.request.fetch(apiUrl, {
          headers: {
            'Authorization': `Bearer ${extractedToken}`,
            'Content-Type': 'application/json',
          },
        });
        const status = response.status();
        let body: any;
        try { body = await response.json(); } catch { body = await response.text(); }

        console.log(`API check ${index + 1}: ${status}`);

        fs.writeFileSync(
          path.join(DIAG_DIR, `api-direct-${endpoint.replace(/\//g, '_')}.json`),
          JSON.stringify({ url: apiUrl, status, body: typeof body === 'string' ? body.substring(0, 1000) : body }, null, 2),
        );
      } catch {
        console.error(`API check ${index + 1} failed`);
      }
    }
  } else {
    console.warn('Token absent');

    // Try using page cookies directly (fetch with credentials)
    const apiViaSession = await page.evaluate(async (gatewayUrl: string) => {
      const endpoints = ['/v1/portal/apis', '/v1/apis', '/apis'];
      const results: Record<string, any> = {};
      for (const ep of endpoints) {
        try {
          const res = await fetch(`${gatewayUrl}${ep}`, { credentials: 'include' });
          let body: any;
          try { body = await res.json(); } catch { body = await res.text(); }
          results[ep] = { status: res.status, body: typeof body === 'string' ? body.substring(0, 500) : body };
        } catch (e: any) {
          results[ep] = { error: e.message };
        }
      }
      return results;
    }, process.env.STOA_GATEWAY_URL || 'https://mcp.gostoa.dev');

    fs.writeFileSync(
      path.join(DIAG_DIR, 'api-session-response.json'),
      JSON.stringify(apiViaSession, null, 2),
    );
  }

  // Also check: does the Portal make any XHR to the backend for /apis?
  // Look at the errors captured after navigating to /apis
  const apisErrors = errors.slice(errorsBeforeApis);
  console.log(`Navigation errors: ${apisErrors.length}`);

  // Close context to save HAR
  await context.close();
  await browser.close();

  // Phase 4: Compile diagnostic report
  console.log('Phase 4: Diagnostic summary');

  const apisError = errors.find(e => e.url.includes('/apis') || e.url.includes('/api'));

  let diagnosis = 'UNKNOWN';

  if (!jwtDiag) {
    diagnosis = 'JWT_ABSENT';
  } else if (!jwtDiag.jwt.claims.realm_access?.roles?.includes('viewer')) {
    diagnosis = 'JWT_MISSING_VIEWER_ROLE';
  } else if (apisError?.wwwAuthenticate?.includes('insufficient_scope')) {
    diagnosis = 'KEYCLOAK_INSUFFICIENT_SCOPE';
  } else if (apisError?.responseBody?.includes('role') || apisError?.responseBody?.includes('permission')) {
    diagnosis = 'BACKEND_RBAC_GUARD';
  } else if (pageState.bodyContains.accessDenied && !pageState.wasRedirected) {
    // Check if the page itself shows "Access Denied" but URL is still /apis
    // This suggests a frontend route guard
    diagnosis = 'FRONTEND_ROUTE_GUARD';
  } else if (pageState.wasRedirected) {
    diagnosis = 'FRONTEND_REDIRECT';
  } else {
    diagnosis = 'OTHER';
  }

  // Check if it's specifically a frontend guard by looking at error details
  if (pageState.bodyContains.accessDenied && pageState.visibleUserInfo?.roles) {
    diagnosis = 'FRONTEND_ROUTE_GUARD';
  }

  const report = `# CAB-1039 diagnostic summary
- Status: ${diagnosis}
- Network errors: ${errors.length}
- Navigation errors: ${apisErrors.length}
- Redirected: ${pageState.wasRedirected}
- Access denied: ${pageState.bodyContains.accessDenied}
`;

  fs.writeFileSync(path.join(DIAG_DIR, 'DIAGNOSTIC-REPORT.md'), report);
  console.log(`Diagnostic complete: ${diagnosis}`);
}

run().catch(() => {
  console.error('Diagnostic failed');
  process.exit(1);
});
