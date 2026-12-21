// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { Route, Routes } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { ServerDetailPage } from '../../pages/servers/ServerDetailPage';
import { createAuthMock, mockServerSubscription, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const key = 'example-key';
const subscription = mockServerSubscription({ api_key: key });
const subscriptions = '*/v1/mcp/subscriptions';
const api = setupServer(
  http.get('*/v1/mcp/servers/:id', () => HttpResponse.json(subscription.server)),
  http.get(subscriptions, () => HttpResponse.json({ items: [] })),
  http.post(subscriptions, () => HttpResponse.json(subscription))
);

describe('regression/CAB-3182', () => {
  beforeAll(() => api.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue({ ...createAuthMock('tenant-admin'), register: vi.fn() });
  });
  afterEach(() => vi.unstubAllGlobals());
  afterAll(() => api.close());

  it('keeps server credentials visible and allows retry after clipboard rejection', async () => {
    renderWithProviders(
      <Routes>
        <Route path="/servers/:serverId" element={<ServerDetailPage />} />
      </Routes>,
      { route: `/servers/${subscription.server_id}` }
    );
    fireEvent.click(await screen.findByRole('button', { name: 'Subscribe & Get API Key' }));
    const copyKey = await screen.findByTitle('Copy API key');
    const [web, desktop] = screen.getAllByRole('button', { name: 'Copy' });
    const writeText = vi.fn().mockResolvedValue(undefined);
    for (const button of [copyKey, web, desktop]) {
      for (const clipboard of [{ writeText: vi.fn().mockRejectedValue(new Error()) }, undefined]) {
        vi.stubGlobal('navigator', { clipboard });
        fireEvent.click(button);
        expect(await screen.findByRole('alert')).toHaveTextContent(/copy manually/i);
        expect(screen.getByText(key)).toBeVisible();
        expect(document.querySelector('.lucide-check')).toBeNull();

        vi.stubGlobal('navigator', { clipboard: { writeText } });
        fireEvent.click(button);
        await waitFor(() => expect(button.querySelector('.lucide-check')).toBeInTheDocument());
        expect(screen.queryByRole('alert')).not.toBeInTheDocument();
        expect(writeText).toHaveBeenLastCalledWith(expect.stringContaining(key));
      }
    }
  });
});
