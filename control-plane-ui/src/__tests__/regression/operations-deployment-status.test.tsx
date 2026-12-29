// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: a recent deployment must show the status that the API reports.
 *
 * Root cause: the Operations page only knew the ArgoCD names (`Synced`, `Syncing`, `Failed`), while
 * the API sends `success`, `in_progress` or `failed`. Every recent deployment looked pending.
 */
import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { OperationsDashboard } from '../../pages/Operations/OperationsDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const api = `${config.api.baseUrl}/v1`;

function renderPage(status: string) {
  const deployment = {
    id: 1,
    component: 'stoa-gateway',
    event_type: 'sync',
    status,
    revision: '9db26f5afbcf',
    timestamp: '2026-12-25T10:00:00Z',
  };
  const noSeries = { status: 'success', data: { resultType: 'vector', result: [] } };
  server.use(
    http.get(`${api}/metrics/query`, () => HttpResponse.json(noSeries)),
    http.get(`${api}/metrics/query_range`, () => HttpResponse.json(noSeries)),
    http.get(`${api}/platform/status`, () =>
      HttpResponse.json({ gitops: { status: 'healthy', components: [] }, events: [deployment] })
    )
  );
  renderWithProviders(<OperationsDashboard />);
}

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe('regression/operations-deployment-status', () => {
  it.each([
    ['success', 'Synced'],
    ['in_progress', 'Syncing'],
    ['failed', 'Failed'],
    ['Synced', 'Synced'],
    ['Syncing', 'Syncing'],
    ['Failed', 'Failed'],
    ['queued', 'Pending'],
  ])('shows a deployment reported as %s as %s', async (status, label) => {
    renderPage(status);

    expect(await screen.findByText('stoa-gateway')).toBeVisible();
    expect(screen.getAllByRole('img').map((icon) => icon.ariaLabel)).toEqual([label]);
  });
});
