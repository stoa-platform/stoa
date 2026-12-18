// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { ToastProvider } from '@stoa/shared/components/Toast';
import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { Applications } from '../../pages/Applications';
import {
  createAuthMock,
  mockApplication,
  mockTenant,
  renderWithProviders,
} from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('Application pagination after deletion', () => {
  it.each([
    { count: 13, from: 2, to: 1, first: 1 },
    { count: 25, from: 3, to: 2, first: 13 },
    { count: 14, from: 2, to: 2, first: 13 },
  ])(
    'shows page $to after deleting the last of $count applications on page $from',
    async ({ count, from, to, first }) => {
      const user = userEvent.setup();
      const tenant = mockTenant();
      const tenantsUrl = `${config.api.baseUrl}/v1/tenants`;
      const appsUrl = `${tenantsUrl}/${tenant.id}/applications`;
      let apps = Array.from({ length: count }, (_, i) =>
        mockApplication({ id: `app-${i + 1}`, tenant_id: tenant.id, display_name: `App ${i + 1}` })
      );
      server.use(
        http.get(tenantsUrl, () => HttpResponse.json([tenant])),
        http.get(`${tenantsUrl}/${tenant.id}/apis`, () => HttpResponse.json([])),
        http.get(appsUrl, () => HttpResponse.json(apps)),
        http.delete(`${appsUrl}/:id`, ({ params }) => {
          apps = apps.filter((app) => app.id !== params.id);
          return new HttpResponse(null, { status: 204 });
        })
      );

      renderWithProviders(
        <ToastProvider>
          <Applications />
        </ToastProvider>
      );
      for (let page = 1; page < from; page++) {
        await user.click(await screen.findByRole('button', { name: 'Next' }));
      }
      expect(screen.getByText(`Page ${from} of ${from}`)).toBeVisible();
      await user.click(screen.getAllByRole('button', { name: 'Delete' }).at(-1)!);
      const dialog = screen.getByRole('dialog');
      expect(dialog).toHaveTextContent(`"App ${count}"`);
      await user.click(within(dialog).getByRole('button', { name: 'Delete' }));

      const expected = Array.from({ length: count - first }, (_, i) => `App ${first + i}`);
      await waitFor(() => {
        const cards = screen.queryAllByRole('heading', { level: 3, name: /^App \d+$/ });
        expect(cards.map((card) => card.textContent)).toEqual(expected);
      });
      if (to === 1) {
        expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();
      } else {
        expect(screen.getByText(`Page ${to} of ${to}`)).toBeVisible();
      }
    }
  );
});
