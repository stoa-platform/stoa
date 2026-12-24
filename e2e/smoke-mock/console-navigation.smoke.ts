import { test, expect, type Page } from '@playwright/test';
import { setupMockRoutes, injectMockAuth, type Role } from './mock-routes';
import { CONSOLE_PAGES } from './console-pages';

const ALL = CONSOLE_PAGES.map(([path]) => path);
const without = (...hidden: string[]) => ALL.filter((path) => !hidden.includes(path));

/** Menus and sub-menus of each role: 14+7, 11+6, 10+6 and 10+6. */
const MENUS: Record<Role, string[]> = {
  'cpi-admin': ALL,
  'tenant-admin': without('/promotions', '/gateways', '/drift', '/tenants'),
  devops: without('/promotions', '/gateways', '/drift', '/tenants', '/mcp-servers'),
  viewer: without('/promotions', '/gateways', '/drift', '/tenants', '/mcp-servers'),
};

async function open(page: Page, role: Role, path: string) {
  await setupMockRoutes(page);
  await injectMockAuth(page, role);
  await page.goto(path);
}

const menu = (page: Page) => page.getByRole('navigation', { name: 'Main navigation' });
const notAvailable = (page: Page) => page.getByRole('heading', { name: 'Screen not available' });

for (const role of Object.keys(MENUS) as Role[]) {
  test(`${role} sees and opens exactly its menus`, async ({ page }) => {
    await open(page, role, '/');
    const links = menu(page).getByRole('link');
    await expect(links).toHaveCount(MENUS[role].length);
    const paths = await links.evaluateAll((all) => all.map((link) => link.getAttribute('href')));
    expect([...paths].sort()).toEqual([...MENUS[role]].sort());

    for (const path of MENUS[role]) {
      await menu(page).locator(`a[href="${path}"]`).click();
      await expect(page).toHaveURL(path);
      await expect(page.locator('main h1, main h2').first()).toBeVisible();
      await expect(notAvailable(page)).toHaveCount(0);
      await expect(page.locator('main')).not.toContainText('Access Denied');
      await expect(page.locator('body')).not.toContainText('Something went wrong');
    }
  });
}

for (const path of ['/operations', '/business', '/deployments', '/mcp/errors', '/unknown']) {
  test(`${path} is refused when opened directly`, async ({ page }) => {
    await open(page, 'cpi-admin', path);
    await expect(notAvailable(page)).toBeVisible();
    await page.getByRole('link', { name: 'Back to the dashboard' }).click();
    await expect(page).toHaveURL('/');
  });
}

test('advanced screens come back with the runtime flag, without a rebuild', async ({ page }) => {
  await page.route('**/runtime-config.js*', (route) =>
    route.fulfill({
      contentType: 'application/javascript',
      body: 'window.__STOA_RUNTIME__ = { VITE_ENABLE_ADVANCED_SCREENS: "true" };',
    }),
  );
  await open(page, 'cpi-admin', '/deployments');
  // This text comes after the traces are loaded: the title alone shows up before a crash.
  await expect(page.getByText('No pipeline traces yet')).toBeVisible();
  await expect(page.locator('body')).not.toContainText('Something went wrong');
  await expect(notAvailable(page)).toHaveCount(0);
});

test('metrics without data are shown as unavailable, never as figures', async ({ page }) => {
  await open(page, 'cpi-admin', '/');
  const main = page.locator('main');
  await expect(main.getByText('Unavailable').first()).toBeVisible();
  await expect(main.getByText('—', { exact: true }).first()).toBeVisible();
  for (const invented of ['12,847', '12 847', '2.3%', '142', '0.92', 'Sample Data']) {
    await expect(main).not.toContainText(invented);
  }
});

test('the mobile menu works from the keyboard', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await open(page, 'viewer', '/');
  const button = page.getByRole('button', { name: 'Open navigation' });
  await expect(menu(page)).toBeHidden();
  await button.press('Enter');
  await expect(page.getByRole('button', { name: 'Close navigation' })).toBeFocused();
  await expect(menu(page)).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(menu(page)).toBeHidden();
  await expect(button).toBeFocused();
});
