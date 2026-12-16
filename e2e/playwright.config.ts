import { defineConfig, devices } from '@playwright/test';
import { defineBddConfig } from 'playwright-bdd';
import * as dotenv from 'dotenv';
import { mkdtempSync, realpathSync, renameSync, rmSync, statSync } from 'node:fs';
import { createRequire } from 'node:module';
import { basename, join, relative, resolve, sep } from 'node:path';

const evidenceDir = process.env.PI2_EVIDENCE_DIR;
dotenv.config();

// Shared CI runs all projects by tag without starting a local stack.
const composeRequested = process.argv.some((arg, index) =>
  arg === '--project=demo-compose' || (arg === '--project' && process.argv[index + 1] === 'demo-compose'),
);

// From e2e, export DEMO_ADMIN_PASSWORD, DEMO_CONSUMER_PASSWORD and PI2_EVIDENCE_DIR (existing private directory outside the repo).
// npm run bddgen && npx playwright test --project=demo-compose --grep @pi2-demo
function prepareProof() {
  if (!evidenceDir?.trim()) throw new Error('PI2_EVIDENCE_DIR is required for demo-compose');
  const repo = realpathSync.native(new URL('../', import.meta.url));
  const outside = (path: string) => relative(repo, path).split(sep)[0] === '..';
  const root = realpathSync.native(evidenceDir);
  const absolute = resolve(evidenceDir);
  if (!outside(absolute) || !outside(root) || realpathSync.native(absolute) !== root || !statSync(root).isDirectory())
    throw new Error('PI2_EVIDENCE_DIR must resolve outside the repository');
  const run = mkdtempSync(join(root, '.pi2-'));
  process.env.PI2_PLAYWRIGHT_RUN = run;
  process.env.PLAYWRIGHT_NO_COPY_PROMPT = '1';
  process.env.PLAYWRIGHT_LAST_RUN_OUTPUT_FILE = join(run, 'last-run.json');
  delete process.env.PW_TEST_REPORTER;
  // Only --list is inspection. Even an empty successful shard must fail without verified proof.
  process.once('exit', code => {
    try {
      if (code === 0 && !process.argv.includes('--list'))
        renameSync(join(run, 'verified'), join(root, basename(run).slice(1)));
    } catch {
      process.exitCode = 1;
      console.error('Missing or unpublishable Compose evidence. Run the complete @pi2-demo scenario.');
    } finally {
      rmSync(run, { recursive: true, force: true });
    }
  });
  return run;
}

const run = composeRequested ? prepareProof() : process.env.TEST_WORKER_INDEX && process.env.PI2_PLAYWRIGHT_RUN;
// Remove when playwright-bdd no longer calls esm.registerESMLoader during generation and worker setup.
const load = createRequire(import.meta.url);
if ((process.env.PLAYWRIGHT_BDD_GEN || run) && load('playwright-bdd/package.json').version === '8.5.1') {
  const pw = load('playwright/package.json');
  if (pw.version !== '1.65.2' || !pw.exports?.['./lib/common']) throw new Error('Review Playwright 1.65.2 ESM adapter');
  const common = load('playwright/lib/common');
  if (typeof common.transform?.installTransformIfNeeded !== 'function') throw new Error('Missing Playwright ESM transform');
  common.esm ??= { registerESMLoader: common.transform.installTransformIfNeeded };
}

const testDir = defineBddConfig({
  features: 'features/**/*.feature',
  steps: 'steps/**/*.ts',
  importTestFrom: 'fixtures/test-base.ts',
  tags: 'not @wip',
});

export default defineConfig({
  testDir,
  fullyParallel: true,
  forbidOnly: !!process.env.CI,
  retries: process.env.CI ? 2 : 0,
  workers: process.env.CI ? 2 : undefined,
  timeout: 60000,
  expect: {
    timeout: 10000,
  },

  ...(run && { outputDir: join(run, 'work'), preserveOutput: 'never' as const }),
  reporter: run ? [['./reporters/compose-reporter.ts']] : [
    ['html', { outputFolder: 'reports/html', open: 'never' }],
    ['json', { outputFile: 'reports/results.json' }],
    ['list'],
    ...(process.env.CI ? [['github'] as const] : []),
  ],

  use: {
    baseURL: process.env.STOA_PORTAL_URL || 'https://portal.gostoa.dev',
    trace: 'on-first-retry',
    screenshot: 'only-on-failure',
    video: 'on-first-retry',
    actionTimeout: 15000,
    navigationTimeout: 30000,
  },

  projects: [
    // Auth setup - runs first to create storage states for all personas
    {
      name: 'auth-setup',
      testDir: './fixtures',
      testMatch: /auth\.setup\.ts/,
      use: {
        headless: true,
      },
    },

    // TTFTC test — Alex Freelance fresh onboarding (no pre-auth)
    {
      name: 'ttftc',
      use: {
        ...devices['Desktop Chrome'],
        baseURL: process.env.STOA_PORTAL_URL || 'https://portal.gostoa.dev',
      },
      dependencies: ['auth-setup'],
      testMatch: /alex-ttftc/,
    },

    // Portal tests
    {
      name: 'portal-chromium',
      use: {
        ...devices['Desktop Chrome'],
        baseURL: process.env.STOA_PORTAL_URL || 'https://portal.gostoa.dev',
        storageState: 'fixtures/.auth/parzival.json',
      },
      dependencies: ['auth-setup'],
      testMatch: /portal/,
    },

    // Console tests
    {
      name: 'console-chromium',
      use: {
        ...devices['Desktop Chrome'],
        baseURL: process.env.STOA_CONSOLE_URL || 'https://console.gostoa.dev',
        storageState: 'fixtures/.auth/parzival.json',
      },
      dependencies: ['auth-setup'],
      testMatch: /console/,
      grepInvert: /@pi2-demo/,
    },

    // Interactive Compose bootstrap provides the account. Never reuse persona state.
    {
      name: 'demo-compose',
      testMatch: /demo-console\.feature\.spec\.[cm]?[jt]s$/,
      testIgnore: run ? [] : /demo-console/,
      grep: /@pi2-demo/,
      timeout: 180_000,
      retries: 0,
      metadata: {
        portal: `http://localhost:${Number(process.env.PORT_PORTAL || 3002)}`,
        api: `http://localhost:${Number(process.env.PORT_API || 8000)}`,
        keycloak: `http://localhost:${Number(process.env.PORT_KEYCLOAK || 8080)}`,
        gateway: `http://localhost:${Number(process.env.PORT_GATEWAY || 8081)}`,
      },
      use: {
        ...devices['Desktop Chrome'],
        baseURL: `http://localhost:${Number(process.env.PORT_CONSOLE || 3000)}`,
        storageState: { cookies: [], origins: [] },
        trace: 'off',
        screenshot: 'off',
        video: 'off',
      },
    },

    // Demo showcase (portal browse + gateway HTTP)
    {
      name: 'demo',
      use: {
        ...devices['Desktop Chrome'],
        baseURL: process.env.STOA_PORTAL_URL || 'https://portal.gostoa.dev',
        storageState: 'fixtures/.auth/art3mis.json',
      },
      dependencies: ['auth-setup'],
      testMatch: /demo-(showcase|ia-pour-tous)/,
    },

    // Gateway API tests (no browser, just HTTP)
    // testMatch must NOT match console-gateways — those are browser tests needing auth
    {
      name: 'gateway',
      use: {
        baseURL: process.env.STOA_GATEWAY_URL || 'https://mcp.gostoa.dev',
      },
      testMatch: /gateway-(access|mtls|uac|federation|credential|dpop|mcp|llm|sender)/,
    },

    // Cross-component integration tests (API-only, no browser)
    {
      name: 'integration',
      use: {
        baseURL: process.env.STOA_API_URL || 'https://api.gostoa.dev',
      },
      testMatch: /integration-/,
    },

    // Standalone API smoke tests (no BDD, no browser)
    {
      name: 'smoke-api',
      testDir: './tests',
      use: {
        baseURL: process.env.STOA_API_URL || 'https://api.gostoa.dev',
      },
      testMatch: /.*-smoke\.spec\.ts/,
    },

    // Cross-validation: seeded data visible in Console (CAB-1993)
    {
      name: 'cross-validation-console',
      testDir: './tests',
      testMatch: /cross-validation-console\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        baseURL: process.env.STOA_CONSOLE_URL || 'https://console.gostoa.dev',
        storageState: 'fixtures/.auth/parzival.json',
      },
      dependencies: ['auth-setup'],
    },

    // Cross-validation: seeded data visible in Portal (CAB-1993)
    {
      name: 'cross-validation-portal',
      testDir: './tests',
      testMatch: /cross-validation-portal\.spec\.ts/,
      use: {
        ...devices['Desktop Chrome'],
        baseURL: process.env.STOA_PORTAL_URL || 'https://portal.gostoa.dev',
        storageState: 'fixtures/.auth/parzival.json',
      },
      dependencies: ['auth-setup'],
    },

  ],

  // Global setup/teardown if needed
  // globalSetup: require.resolve('./fixtures/global-setup.ts'),
  // globalTeardown: require.resolve('./fixtures/global-teardown.ts'),
});
