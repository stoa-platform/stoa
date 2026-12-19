// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { AdminAccessRequests } from '../../pages/AdminAccessRequests';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

describe('regression/access-requests-pagination', () => {
  it('returns to page one when 26 requests drop to 25', async ({ onTestFinished }) => {
    const rows = Array.from({ length: 26 }, (_, id) => ({ id, email: `user${id}@example.com` }));
    const handler = http.get('*/v1/admin/access-requests', ({ request }) => {
      const end = Number(new URL(request.url).searchParams.get('page')) * 25;
      return HttpResponse.json({ data: rows.slice(end - 25, end), total: rows.length });
    });
    const server = setupServer(handler);
    server.listen();
    onTestFinished(() => server.close());
    const authSpy = vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    onTestFinished(() => authSpy.mockRestore());

    const { queryClient } = renderWithProviders(<AdminAccessRequests />);
    fireEvent.click((await screen.findAllByRole('button'))[1]);
    expect(await screen.findByText('user25@example.com')).toBeVisible();
    rows.pop();
    await act(() => queryClient.invalidateQueries());
    expect(await screen.findByText('user0@example.com')).toBeVisible();
    expect(screen.getAllByText(/@example.com/)).toHaveLength(25);
  });
});
