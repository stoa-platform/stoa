// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { config } from '../../config';
import { InternalApisList } from '../../pages/InternalApis/InternalApisList';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderBackends(count: number) {
  const user = userEvent.setup();
  server.use(
    http.get(`${config.api.baseUrl}/v1/proxy-backends`, () => {
      const items = Array.from({ length: count }, (_, i) => ({
        id: String(i + 1),
        name: `backend-${i + 1}`,
        display_name: `Backend ${i + 1}`,
        base_url: `https://backend-${i + 1}.example.com`,
        auth_type: 'basic',
        rate_limit_rpm: 0,
        circuit_breaker_enabled: false,
        status: 'active',
      }));
      return HttpResponse.json({ items, total: count });
    })
  );

  renderWithProviders(
    <ToastProvider>
      <InternalApisList />
    </ToastProvider>
  );

  return {
    next: async () => user.click(await screen.findByRole('button', { name: 'Next' })),
    previous: () => user.click(screen.getByRole('button', { name: 'Previous' })),
    refresh: (newCount: number) => {
      count = newCount;
      return user.click(screen.getByRole('button', { name: 'Refresh' }));
    },
  };
}

describe('regression/internal APIs pagination', () => {
  it('returns to page one when refreshing from 21 to 20 backends', async () => {
    const list = renderBackends(21);
    await list.next();
    expect(screen.getByText('Backend 21')).toBeVisible();

    await list.refresh(20);
    expect(await screen.findByText('Backend 1')).toBeVisible();
    expect(screen.getByText('Backend 20')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();

    await list.refresh(21);
    expect(await screen.findByText('1 / 2')).toBeVisible();
  });

  it('moves from page three to page two when refreshing from 41 to 21 backends', async () => {
    const list = renderBackends(41);
    await list.next();
    await list.next();
    expect(screen.getByText('Backend 41')).toBeVisible();

    await list.refresh(21);
    expect(await screen.findByText('2 / 2')).toBeVisible();
    expect(screen.getByText('Backend 21')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();

    await list.previous();
    expect(screen.getByText('1 / 2')).toBeVisible();
    expect(screen.getByText('Backend 1')).toBeVisible();
  });

  it('keeps the current page when it still exists after refresh', async () => {
    const list = renderBackends(41);
    await list.next();
    expect(screen.getByText('2 / 3')).toBeVisible();

    await list.refresh(40);
    expect(await screen.findByText('2 / 2')).toBeVisible();
    expect(screen.getByText('Backend 21')).toBeVisible();
    expect(screen.getByText('Backend 40')).toBeVisible();
  });
});
