// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient } from '@tanstack/react-query';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { ExecutionHistoryPage } from '../../pages/executions/ExecutionHistory';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('viewer'),
}));

const listUrl = '*/v1/usage/me/executions';

function executionPage(page: number, total: number, apiName?: string) {
  const items = apiName
    ? [{ id: 'exec-1', api_name: apiName, status: 'success', started_at: '2026-02-19T14:00:00Z' }]
    : [];
  return HttpResponse.json({ items, page, total, page_size: 20 });
}

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

beforeEach(() => {
  server.use(
    http.get(`${listUrl}/taxonomy`, () =>
      HttpResponse.json({ items: [], total_executions: 21, total_errors: 0, error_rate: 0 })
    )
  );
});

describe('regression/execution history pagination', () => {
  it('returns to the last valid page when execution totals shrink', async () => {
    const user = userEvent.setup();
    const pages: number[] = [];
    server.use(
      http.get(listUrl, ({ request }) => {
        const params = new URL(request.url).searchParams;
        if (params.get('status') !== 'success') return executionPage(1, 0);

        const page = Number(params.get('page'));
        pages.push(page);
        if (page === 2) return executionPage(2, 20);
        return pages.length === 1
          ? executionPage(1, 21, 'Orders API')
          : executionPage(1, 20, 'Products API');
      })
    );
    // Keep the first page cached across navigation, as in the Portal.
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderWithProviders(<ExecutionHistoryPage />, { queryClient });

    await user.selectOptions(screen.getByLabelText('Filter by status'), 'success');
    await user.click(await screen.findByRole('button', { name: 'Next' }));

    expect(await screen.findByText('Products API')).toBeInTheDocument();
    expect(screen.getByLabelText('Filter by status')).toHaveValue('success');
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();
    expect(pages).toEqual([1, 2, 1]);
  });

  it('keeps the current page available for retry on request failure', async () => {
    const user = userEvent.setup();
    const pages: number[] = [];
    server.use(
      http.get(listUrl, ({ request }) => {
        const page = Number(new URL(request.url).searchParams.get('page'));
        pages.push(page);
        if (page === 1) return executionPage(1, 21, 'Orders API');
        if (pages.length === 2) return new HttpResponse(null, { status: 500 });
        return executionPage(2, 21, 'Products API');
      })
    );
    renderWithProviders(<ExecutionHistoryPage />);

    await user.click(await screen.findByRole('button', { name: 'Next' }));
    await user.click(await screen.findByRole('button', { name: 'Retry' }));

    expect(await screen.findByText('Products API')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 2 (21 total)')).toBeInTheDocument();
    expect(pages).toEqual([1, 2, 2]);
  });

  it('keeps a genuine empty result on page one', async () => {
    const pages: number[] = [];
    server.use(
      http.get(listUrl, ({ request }) => {
        pages.push(Number(new URL(request.url).searchParams.get('page')));
        return executionPage(1, 0);
      })
    );
    renderWithProviders(<ExecutionHistoryPage />);

    expect(await screen.findByText('No executions found')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();
    expect(pages).toEqual([1]);
  });
});
