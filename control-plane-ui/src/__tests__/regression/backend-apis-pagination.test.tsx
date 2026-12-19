// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { ToastProvider } from '@stoa/shared/components/Toast';
import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { BackendApisList } from '../../pages/BackendApis/BackendApisList';
import { createAuthMock, mockBackendApi, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const admin = createAuthMock('tenant-admin');
const url = `${config.api.baseUrl}/v1/tenants/${admin.user.tenant_id}/backend-apis`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(admin);
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

function backendApis(count: number) {
  return Array.from({ length: count }, (_, i) =>
    mockBackendApi({
      id: `api-${i + 1}`,
      name: `api-${i + 1}`,
      display_name: `Backend API ${i + 1}`,
    })
  );
}

async function openPageTwo(count: number) {
  const user = userEvent.setup();
  let items = backendApis(count);
  server.use(
    http.get(url, () => HttpResponse.json({ items, total: items.length, page: 1, page_size: 50 })),
    http.delete(`${url}/:id`, ({ params }) => {
      items = items.filter((api) => api.id !== params.id);
      return new HttpResponse(null, { status: 204 });
    })
  );
  const { queryClient } = renderWithProviders(
    <ToastProvider>
      <BackendApisList />
    </ToastProvider>
  );
  await user.click(await screen.findByRole('button', { name: 'Next' }));
  expect(screen.getByText('2 / 2')).toBeVisible();
  expect(screen.getByText(`Backend API ${count}`)).toBeVisible();

  async function refresh(nextCount: number) {
    items = backendApis(nextCount);
    await act(() => queryClient.invalidateQueries());
  }
  return { user, refresh };
}

describe('Backend API pagination', () => {
  it('returns to the first page after deleting the only backend API on page two', async () => {
    const { user, refresh } = await openPageTwo(21);
    await user.click(screen.getByRole('button', { name: 'Delete' }));
    const dialog = screen.getByRole('dialog');
    await user.click(within(dialog).getByRole('button', { name: 'Delete' }));

    expect(await screen.findByText('Backend API 1')).toBeVisible();
    expect(screen.getAllByRole('row', { name: /Backend API \d+/ })).toHaveLength(20);
    expect(screen.queryByText('Backend API 21')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Next' })).not.toBeInTheDocument();

    await refresh(21);
    expect(await screen.findByText('1 / 2')).toBeVisible();
  });

  it('keeps the current page when it remains valid after refresh', async () => {
    const { refresh } = await openPageTwo(22);
    await refresh(21);

    expect(await screen.findByText('21 results')).toBeVisible();
    expect(screen.getByText('2 / 2')).toBeVisible();
    expect(screen.getByText('Backend API 21')).toBeVisible();
    expect(screen.queryByText('Backend API 22')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Previous' })).toBeEnabled();
    expect(screen.getByRole('button', { name: 'Next' })).toBeDisabled();
  });
});
