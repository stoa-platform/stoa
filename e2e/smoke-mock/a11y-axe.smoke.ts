import { test, expect } from '@playwright/test';
import { setupMockRoutes, injectMockAuth } from './mock-routes';
import { CONSOLE_PAGES } from './console-pages';
import { scanPage } from '../fixtures/axe-helper';

/**
 * axe-core WCAG 2.1 AA smoke tests — Console pages (CAB-1995)
 *
 * Reuses the mocked backend from console-pages.smoke.ts.
 * Scans each page for accessibility violations at the configured threshold.
 * Violations are always attached as JSON for tracking, even on pass.
 */

test.beforeEach(async ({ page }) => {
  await setupMockRoutes(page);
  await injectMockAuth(page, 'cpi-admin');
});

for (const [path, name] of CONSOLE_PAGES) {
  test(`a11y: ${name} has no critical WCAG violations`, async ({ page }, testInfo) => {
    await page.goto(path);

    // Wait for the app to render (Keycloak init + route resolution)
    await page.waitForLoadState('networkidle');
    await expect(page.locator('main h1, main h2').first()).toBeVisible();
    await expect(page.locator('body')).not.toContainText('Something went wrong');

    const result = await scanPage(page);

    // Always attach violation details for tracking
    await testInfo.attach('a11y-violations.json', {
      body: JSON.stringify(
        {
          page: name,
          path,
          threshold: process.env.A11Y_IMPACT_THRESHOLD ?? 'critical',
          violations: result.violations,
          totalAllSeverities: result.totalAll,
        },
        null,
        2,
      ),
      contentType: 'application/json',
    });

    expect(result.violations, result.summary).toHaveLength(0);
  });
}
