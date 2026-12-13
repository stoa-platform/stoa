import { defineConfig, devices } from '@playwright/test';
import { defineBddConfig } from 'playwright-bdd';
import * as dotenv from 'dotenv';

dotenv.config();

const local = (port: string | undefined, defaultPort: number) =>
  `http://localhost:${Number(port || defaultPort)}`;
// Only discover the local journey when the caller explicitly selects its project.
const composeSelected = process.argv.some((arg, i) =>
  arg === '--project=demo-compose' || (arg === '--project' && process.argv[i + 1] === 'demo-compose'),
);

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

  reporter: [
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

    {
      name: 'demo-compose',
      testMatch: composeSelected ? /demo-console\.feature\.spec\.js$/ : [],
      grep: /@pi2-demo/,
      retries: 0,
      timeout: 120000,
      metadata: {
        keycloak: local(process.env.PORT_KEYCLOAK, 8080),
        api: local(process.env.PORT_API, 8000),
        gateway: local(process.env.PORT_GATEWAY, 8081),
      },
      use: {
        ...devices['Desktop Chrome'],
        baseURL: local(process.env.PORT_CONSOLE, 3000),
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
