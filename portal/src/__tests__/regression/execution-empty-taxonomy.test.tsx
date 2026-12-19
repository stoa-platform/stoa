// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { ExecutionHistoryPage } from '../../pages/executions/ExecutionHistory';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('viewer') }));

const server = setupServer(
  http.get('*/v1/usage/me/executions', () =>
    HttpResponse.json({ items: [], total: 0, page: 1, page_size: 20 })
  ),
  http.get('*/v1/usage/me/executions/taxonomy', () =>
    HttpResponse.json({ items: [], total_errors: 0, total_executions: 12, error_rate: 0 })
  )
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());

describe('Execution history error breakdown', () => {
  it('hides the empty message while the taxonomy loads', () => {
    renderWithProviders(<ExecutionHistoryPage />);
    expect(screen.queryByText('No errors')).not.toBeInTheDocument();
  });

  it('shows the empty message when the taxonomy has no items', async () => {
    renderWithProviders(<ExecutionHistoryPage />);
    await screen.findByText('12');
    expect(screen.getByText('No errors')).toBeInTheDocument();
  });
});
