// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, screen, waitFor, within } from '@testing-library/react';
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
const execution = {
  id: 'exec-1',
  api_name: 'Orders API',
  status: 'success',
  status_code: 200,
  started_at: '2026-02-19T14:00:00Z',
};

function listFailure() {
  return HttpResponse.json({ detail: 'Unexpected database response' }, { status: 500 });
}

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

beforeEach(() => {
  server.use(
    http.get(`${listUrl}/taxonomy`, () =>
      HttpResponse.json({ items: [], total_executions: 42, total_errors: 0, error_rate: 0 })
    )
  );
});

describe('regression/execution history errors', () => {
  it('shows a generic alert and keeps the taxonomy stats when the list returns HTTP 500', async () => {
    server.use(http.get(listUrl, listFailure));
    renderWithProviders(<ExecutionHistoryPage />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Failed to load execution history.');
    expect(screen.queryByText('No executions found')).not.toBeInTheDocument();
    expect(screen.queryByText(/Unexpected database response/)).not.toBeInTheDocument();
    expect(await screen.findByText('42')).toBeInTheDocument();
  });

  it('retries the same filtered page and displays the recovered rows', async () => {
    const user = userEvent.setup();
    const requests: URLSearchParams[] = [];
    let finishRetry!: () => void;
    const retryPending = new Promise<void>((resolve) => {
      finishRetry = resolve;
    });
    server.use(
      http.get(listUrl, async ({ request }) => {
        const params = new URL(request.url).searchParams;
        if (params.get('page') === '2') {
          requests.push(params);
          if (requests.length === 1) return listFailure();
          await retryPending;
          return HttpResponse.json({ items: [execution], total: 21, page: 2, page_size: 20 });
        }
        return HttpResponse.json({ items: [execution], total: 21, page: 1, page_size: 20 });
      })
    );
    renderWithProviders(<ExecutionHistoryPage />);

    await user.selectOptions(screen.getByLabelText('Filter by status'), 'success');
    await user.click(await screen.findByRole('button', { name: 'Next' }));
    await user.click(await screen.findByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Retry' })).toBeDisabled());
    finishRetry();

    expect(await screen.findByText('Orders API')).toBeInTheDocument();
    expect(screen.getByText('Page 2 of 2 (21 total)')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    const expected = { page: '2', page_size: '20', status: 'success' };
    expect(requests.map((params) => Object.fromEntries(params))).toEqual([expected, expected]);
  });

  it('keeps cached rows visible when a background refresh fails', async () => {
    server.use(
      http.get(listUrl, () =>
        HttpResponse.json({ items: [execution], total: 1, page: 1, page_size: 20 })
      )
    );
    const { queryClient, rerender } = renderWithProviders(<ExecutionHistoryPage />);
    expect(await screen.findByText('Orders API')).toBeInTheDocument();

    server.use(http.get(listUrl, listFailure));
    await act(() => queryClient.refetchQueries({ queryKey: ['executions'] }));
    rerender(<ExecutionHistoryPage />);

    expect(screen.getByText('Orders API')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('shows the empty state for an HTTP 200 response with no rows', async () => {
    server.use(
      http.get(listUrl, () => HttpResponse.json({ items: [], total: 0, page: 1, page_size: 20 }))
    );
    renderWithProviders(<ExecutionHistoryPage />);

    expect(await screen.findByText('No executions found')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});

describe('regression/CAB-3192', () => {
  const taxonomyUrl = `${listUrl}/taxonomy`;
  const taxonomyFailure = http.get(taxonomyUrl, () => HttpResponse.json({}, { status: 500 }));
  const taxonomy = {
    items: [{ category: 'upstream', count: 1, avg_duration_ms: 125, percentage: 100 }],
    total_executions: 10,
    total_errors: 1,
    error_rate: 0.1,
  };
  const failedOrder = {
    ...execution,
    status: 'error',
    status_code: 502,
    duration_ms: 125,
    error_category: 'upstream',
  };
  const listOrders = vi.fn(() =>
    HttpResponse.json({ items: [failedOrder], total: 1, page: 1, page_size: 20 })
  );

  beforeEach(() => {
    listOrders.mockClear();
    server.use(http.get(listUrl, listOrders));
  });

  it('shows unavailable counts and keeps the list usable on taxonomy HTTP 500', async () => {
    server.use(taxonomyFailure);
    renderWithProviders(<ExecutionHistoryPage />);

    expect(screen.getAllByText('—')).toHaveLength(2);
    expect(await screen.findByText('Orders API')).toBeInTheDocument();
    expect(screen.getByText('502')).toBeInTheDocument();
    const alert = await screen.findByRole('alert');
    expect(alert).toHaveTextContent('Failed to load execution statistics.');
    expect(within(alert).getByRole('button', { name: 'Retry' })).toBeEnabled();
    expect(screen.getByLabelText('Filter by status')).toBeEnabled();
    expect(screen.getAllByText('—')).toHaveLength(2);
    expect(screen.queryByText('0')).not.toBeInTheDocument();
    expect(screen.queryByText('No errors')).not.toBeInTheDocument();
  });

  it('retries only the taxonomy and restores the counters', async () => {
    const user = userEvent.setup();
    let finishRetry!: () => void;
    const retryPending = new Promise<void>((resolve) => {
      finishRetry = resolve;
    });
    server.use(taxonomyFailure);
    renderWithProviders(<ExecutionHistoryPage />);
    expect(await screen.findByText('Orders API')).toBeInTheDocument();
    const alert = await screen.findByRole('alert');

    server.use(
      http.get(taxonomyUrl, async () => {
        await retryPending;
        return HttpResponse.json(taxonomy);
      })
    );
    await user.click(within(alert).getByRole('button', { name: 'Retry' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Retry' })).toBeDisabled());
    finishRetry();

    expect(await screen.findByText('10')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.getByText('Upstream: 1')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(listOrders).toHaveBeenCalledTimes(1);
  });

  it('shows real zeros and No errors when the taxonomy succeeds', async () => {
    server.use(
      http.get(listUrl, () => HttpResponse.json({ items: [], total: 0, page: 1, page_size: 20 })),
      http.get(taxonomyUrl, () =>
        HttpResponse.json({ items: [], total_executions: 0, total_errors: 0, error_rate: 0 })
      )
    );
    renderWithProviders(<ExecutionHistoryPage />);

    expect(await screen.findByText('No errors')).toBeInTheDocument();
    expect(screen.getAllByText('0')).toHaveLength(2);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('keeps cached statistics visible after a failed refresh', async () => {
    server.use(http.get(taxonomyUrl, () => HttpResponse.json(taxonomy)));
    const { queryClient, rerender } = renderWithProviders(<ExecutionHistoryPage />);
    expect(await screen.findByText('10')).toBeInTheDocument();

    server.use(taxonomyFailure);
    await act(() => queryClient.refetchQueries({ queryKey: ['execution-taxonomy'] }));
    rerender(<ExecutionHistoryPage />);

    expect(queryClient.getQueryState(['execution-taxonomy'])?.status).toBe('error');
    expect(screen.getByText('10')).toBeInTheDocument();
    expect(screen.getByText('1')).toBeInTheDocument();
    expect(screen.getByText('Upstream: 1')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
