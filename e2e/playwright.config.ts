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

function prepareProof() {
  if (!evidenceDir?.trim()) throw new Error('PI2_EVIDENCE_DIR is required for demo-compose');
  const repo = realpathSync.native(new URL('../', import.meta.url));
  const outside = (path: string) => relative(repo, path).split(sep)[0] === '..';
  // Resolve links before collapsing "..". Reject ambiguous spellings and missing directories.
  const root = realpathSync.native(evidenceDir);
  const absolute = resolve(evidenceDir);
  if (!outside(absolute) || !outside(root) || realpathSync.native(absolute) !== root || !statSync(root).isDirectory())
    throw new Error('PI2_EVIDENCE_DIR must resolve outside the repository');

  const run = mkdtempSync(join(root, '.pi2-'));
  process.env.PI2_PLAYWRIGHT_RUN = run;
  process.env.PLAYWRIGHT_NO_COPY_PROMPT = '1';
  process.env.PLAYWRIGHT_LAST_RUN_OUTPUT_FILE = join(run, 'last-run.json');
  delete process.env.PW_TEST_REPORTER;
  // Publish only after successful teardown. Never clean the caller's directory.
  process.once('exit', code => {
    try {
      if (code === 0 && !process.argv.includes('--list'))
        renameSync(join(run, 'verified'), join(root, basename(run).slice(1)));
    } catch {
      process.exitCode = 1;
      console.error('Cannot publish verified Compose evidence');
    } finally {
      rmSync(run, { recursive: true, force: true });
    }
  });
  return run;
}

// Workers reload this config without the runner's command-line arguments.
const workerRun = process.env.TEST_WORKER_INDEX && process.env.PI2_PLAYWRIGHT_RUN;
const run = composeRequested ? prepareProof() : workerRun;

// playwright-bdd 8.5 loads steps in both phases. Playwright 1.65 moved ESM setup into the transform.
if (process.env.PLAYWRIGHT_BDD_GEN || workerRun) {
  const common = createRequire(import.meta.url)('playwright/lib/common');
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
  reporter: run ? [] : [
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
