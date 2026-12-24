// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { expect, gateway, json, send, test } from './fixtures';

test('catalog, API detail, sandbox, subscription and sign-out', async ({ page, portal }) => {
  await page.route(gateway, (route) => json(route, { orders: 3 }));

  await page.goto('/');
  await page
    .getByRole('link', { name: /Orders API/ })
    .first()
    .click();
  await expect(page.getByText('Updated —')).toBeVisible();
  await page.reload(); // the address must work on its own
  await expect(page.getByText('Updated —')).toBeVisible();

  await page.getByRole('link', { name: 'Try this API' }).click();
  await send(page);
  await expect(page.getByText(/"orders": 3/)).toBeVisible();

  await page.getByRole('link', { name: 'Back to API Details' }).click();
  await page.getByRole('button', { name: 'Subscribe' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('radio', { name: /Starter/ })).toBeChecked();
  await dialog.getByRole('button', { name: 'Subscribe' }).click();
  await expect(page.getByRole('button', { name: 'Done' })).toBeVisible();
  expect(portal.bodies('POST /v1/subscriptions')).toEqual([
    expect.objectContaining({ application_id: 'app-1', api_id: 'orders', plan_id: 'plan-1' }),
  ]);
  await page.getByRole('button', { name: 'Done' }).click();

  await page.getByRole('button', { name: 'User menu' }).click();
  await page.getByRole('button', { name: 'Sign out' }).click();
  await expect(page.getByRole('heading', { name: 'Signed out' })).toBeVisible();
  expect(new URL(page.url()).searchParams.get('post_logout_redirect_uri')).toBeTruthy();
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Access your developer account' })).toBeVisible();
});
