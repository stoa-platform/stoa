// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { delay, http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { APITestingSandbox } from '../../pages/apis/APITestingSandbox';
import { createPortalEnvironmentMock, mockAPI, renderWithProviders } from '../../test/helpers';

vi.mock('../../hooks/useAPIs', () => ({
  useAPI: () => ({ data: mockAPI({ endpoints: [{ path: '/items' }] }) }),
}));
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => createPortalEnvironmentMock(),
}));
vi.mock('../../config', () => ({
  config: {
    portalMode: 'production',
    baseDomain: 'example.test',
    testing: { requireSandboxConfirmation: true },
    features: { enableI18n: false },
  },
}));

const server = setupServer();

describe('regression/sandbox request lifecycle', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('sends after one confirmation, hides the query from history, and can be cancelled', async () => {
    let calls = 0;
    server.use(
      http.get('https://apis.example.test/items', async () => {
        if (++calls > 1) await delay('infinite');
        return HttpResponse.json({ ok: true });
      })
    );
    renderWithProviders(<APITestingSandbox />);
    const path = screen.getByRole('textbox', { name: 'Request path' });
    fireEvent.change(path, { target: { value: '/items?api_key=s3cret' } });
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await userEvent.click(screen.getByRole('checkbox'));
    await userEvent.click(screen.getByRole('button', { name: /confirm|continue|proceed/i }));

    expect(await screen.findByTitle('/items')).toBeInTheDocument();
    expect(calls).toBe(1);

    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    await waitFor(() => expect(calls).toBe(2));
    await userEvent.click(screen.getByRole('button', { name: 'Cancel request' }));
    expect(await screen.findByText('Cancelled')).toBeInTheDocument();
  });
});
