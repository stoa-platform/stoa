// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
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
    portalMode: 'non-production',
    baseDomain: 'example.test',
    testing: { availableEnvironments: ['dev'] },
    features: { enableI18n: false },
  },
}));

const server = setupServer();
const headers = { 'Content-Type': 'application/json; charset=utf-8' };

async function sendRequest(response: Response) {
  server.use(http.get('https://apis.dev.example.test/items', () => response));
  const user = userEvent.setup();
  renderWithProviders(<APITestingSandbox />);
  await user.click(screen.getByRole('button', { name: 'Send' }));
  await screen.findByRole('button', { name: 'Copy' });
  return user;
}

describe('sandbox responses', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('preserves empty 204 JSON response', async () => {
    const user = await sendRequest(
      new Response(null, { status: 204, statusText: 'No Content', headers })
    );

    expect(screen.getAllByText('204')).toHaveLength(2);
    expect(screen.getByText('No Content')).toBeInTheDocument();
    expect(screen.getByText('null')).toBeInTheDocument();
    expect(screen.getByTitle('/items')).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Raw' }));
    expect(screen.getByText('', { selector: 'pre' })).toBeEmptyDOMElement();
    await user.click(screen.getByRole('button', { name: /^Headers\s*1$/ }));
    expect(screen.getByText(headers['Content-Type'])).toBeInTheDocument();
  });

  it('preserves malformed JSON error response', async () => {
    const raw = '{"message":';
    const user = await sendRequest(
      new Response(raw, { status: 502, statusText: 'Bad Gateway', headers })
    );

    expect(screen.getAllByText('502')).toHaveLength(2);
    expect(screen.getByText('Bad Gateway')).toBeInTheDocument();
    expect(screen.getByText(raw)).toBeInTheDocument();
    expect(screen.queryByText('Network Error')).not.toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: /^Headers\s*1$/ }));
    expect(screen.getByText(headers['Content-Type'])).toBeInTheDocument();
  });

  it('parses valid JSON response', async () => {
    await sendRequest(HttpResponse.json('ready'));

    expect(screen.getAllByText('200')).toHaveLength(2);
    expect(screen.getByText('ready')).toBeInTheDocument();
  });

  it('shows the original JSON text in Raw and formatted JSON in Pretty', async () => {
    const raw = '{"amount":  1.00}\n';
    const user = await sendRequest(new Response(raw, { headers }));

    await user.click(screen.getByRole('button', { name: 'Raw' }));
    expect(screen.getByText(/"amount"/).textContent).toBe(raw);
    await user.click(screen.getByRole('button', { name: 'Pretty' }));
    expect(screen.getByText(/"amount"/).textContent).toBe('{\n  "amount": 1\n}');
  });

  it('keeps network error on fetch rejection', async () => {
    await sendRequest(HttpResponse.error());

    expect(screen.getByText('Network Error').parentElement).toHaveTextContent(
      /^0\s*Network Error$/
    );
    expect(screen.getByText('No recent tests')).toBeInTheDocument();
  });
});
