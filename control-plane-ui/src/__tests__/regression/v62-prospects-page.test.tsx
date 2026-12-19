// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { AdminProspects } from '../../pages/AdminProspects';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { mockProspectsMetrics, mockProspectsResponse } from '../../test/mocks/data';
import { server } from '../../test/mocks/server';

const prospectsUrl = `${config.api.baseUrl}/v1/admin/prospects`;

describe('AdminProspects pagination', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => {
    server.resetHandlers();
    vi.restoreAllMocks();
  });
  afterAll(() => server.close());

  it('returns to page one when the last prospect on page two is removed', async () => {
    const user = userEvent.setup();
    const prospects = Array.from({ length: 26 }, (_, index) => ({
      ...mockProspectsResponse.data[0],
      id: String(index),
      company: index === 0 ? 'Acme Corp' : `Company ${index}`,
    }));
    server.use(
      http.get(prospectsUrl, ({ request }) => {
        const params = new URL(request.url).searchParams;
        const page = Number(params.get('page'));
        const limit = Number(params.get('limit'));
        return HttpResponse.json({
          data: prospects.slice((page - 1) * limit, page * limit),
          meta: { total: prospects.length, page, limit },
        });
      }),
      http.get(`${prospectsUrl}/metrics`, () => HttpResponse.json(mockProspectsMetrics))
    );

    renderWithProviders(<AdminProspects />);
    const pagination = await screen.findByText('Page 1 of 2');
    const [, next] = within(pagination.parentElement!).getAllByRole('button');

    prospects.pop();
    await user.click(next);

    await waitFor(() => {
      expect(screen.getByText('25 prospects')).toBeVisible();
      expect(screen.getByText('Acme Corp')).toBeVisible();
    });
  });
});
