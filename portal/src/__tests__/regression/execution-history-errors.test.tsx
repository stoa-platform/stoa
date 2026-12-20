// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, screen, waitFor } from '@testing-library/react';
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
