// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { defineConfig } from '@playwright/test';

/**
 * Developer journey on the built portal, with every backend mocked.
 * Run `npm run build` then `npm run test:e2e` in portal/.
 * PORTAL_URL targets a running container instead of the local build.
 */
const target = process.env.PORTAL_URL;

export default defineConfig({
  testDir: '.',
  testMatch: '*.journey.ts',
  fullyParallel: true,
  forbidOnly: Boolean(process.env.CI),
  workers: 2,
  timeout: 30_000,
  reporter: [['list']],
  outputDir: '../test-results/portal-mock',
  use: {
    baseURL: target ?? 'http://localhost:4174',
    actionTimeout: 5_000,
    trace: 'retain-on-failure',
  },
  webServer: target
    ? undefined
    : {
        command: 'npm run preview -- --port 4174 --strictPort',
        cwd: '../../portal',
        port: 4174,
        reuseExistingServer: false,
      },
});
