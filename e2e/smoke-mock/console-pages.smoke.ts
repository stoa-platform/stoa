import { test, expect } from '@playwright/test';
import { setupMockRoutes, injectMockAuth } from './mock-routes';
import { CONSOLE_PAGES } from './console-pages';

/** Every active console screen renders its own content with a mocked backend. */
for (const [path, name] of CONSOLE_PAGES) {
  test(`${name} page loads`, async ({ page }) => {
    const errors: string[] = [];
    page.on('pageerror', (error) => errors.push(error.message));
    await setupMockRoutes(page);
    await injectMockAuth(page, 'cpi-admin');
    await page.goto(path);
    await expect(page.locator('main h1, main h2').first()).toBeVisible();
    await page.waitForLoadState('networkidle');
    await expect(page.locator('body')).not.toContainText('Something went wrong');
    await expect(page.getByRole('heading', { name: 'Screen not available' })).toHaveCount(0);
    expect(errors).toEqual([]);
  });
}
