// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { mockAPI, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';
import { ApiToolTrial } from './ApiToolTrial';

const api = mockAPI({ id: 'payments', name: 'Payments', tenantId: 'acme' });
const inputSchema = { type: 'object', properties: { id: { type: 'string' } } };
const tool = (name: string, extra = {}) => ({ name, description: name, inputSchema, ...extra });
const list = (tools: unknown) =>
  server.use(http.get('*/mcp/v1/tools', () => HttpResponse.json(tools as never)));

const dev = { name: 'dev', label: 'Development', is_current: true };
const environment = vi.fn();
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => environment(),
}));

describe('ApiToolTrial', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    config.portalMode = 'non-production';
    config.testing.requireSandboxConfirmation = true;
    environment.mockReturnValue({ activeConfig: dev });
  });
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('offers only the tools of this API and invokes the selected one', async () => {
    list([
      tool('acme:payments:get_payment'),
      tool('acme:payments:refund'),
      tool('acme:payments-old:get_payment'),
      tool('other:payments:get_payment'),
      tool('stoa_catalog'),
    ]);
    let body: unknown;
    server.use(
      http.post('*/mcp/v1/tools/invoke', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ content: [{ type: 'text', text: 'refunded' }] });
      })
    );
    renderWithProviders(<ApiToolTrial api={api} />);

    const select = await screen.findByLabelText('Operation');
    expect([...select.querySelectorAll('option')].map((o) => o.textContent)).toEqual([
      'get_payment',
      'refund',
    ]);
    fireEvent.change(select, { target: { value: 'acme:payments:refund' } });
    fireEvent.change(screen.getByPlaceholderText('Enter id...'), { target: { value: '42' } });
    fireEvent.click(screen.getByRole('button', { name: 'Invoke Tool' }));

    expect(await screen.findByText(/refunded/)).toBeInTheDocument();
    expect(body).toEqual({ tool: 'acme:payments:refund', arguments: { id: '42' } });
  });

  it.each([{}, { annotations: { title: 'Payments' } }, { tenant_id: 'acme' }])(
    'leaves out a tool that does not name its tenant: %j',
    async (extra) => {
      list([tool('payments', extra)]);
      renderWithProviders(<ApiToolTrial api={api} />);

      expect(await screen.findByText(/No tool of this API is available/)).toBeInTheDocument();
    }
  );

  it.each([
    { activeConfig: { ...dev, is_current: false } },
    { activeConfig: dev, error: 'HTTP 503' },
  ])('calls no gateway unless its environment is on display: %j', (state) => {
    environment.mockReturnValue(state);
    renderWithProviders(<ApiToolTrial api={api} />); // a request would fail the test
    expect(screen.getByText(/only be tried in the environment of this/)).toBeInTheDocument();
  });

  it('reports a load failure and retries', async () => {
    server.use(http.get('*/mcp/v1/tools', () => new HttpResponse(null, { status: 503 })));
    renderWithProviders(<ApiToolTrial api={api} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the tools');

    list([tool('acme:payments:get_payment')]);
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('button', { name: 'Invoke Tool' })).toBeEnabled();
  });

  it('asks again before production calls after a change of environment', async () => {
    const prod = { name: 'prod', label: 'Production', is_current: true };
    environment.mockReturnValue({ activeConfig: prod });
    list([tool('acme:payments:get_payment')]);
    const { rerender } = renderWithProviders(<ApiToolTrial api={api} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Test on production' }));
    expect(screen.queryByRole('button', { name: 'Invoke Tool' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /I Understand/ }));
    expect(await screen.findByRole('button', { name: 'Invoke Tool' })).toBeEnabled();

    environment.mockReturnValue({ activeConfig: { ...dev, is_current: false } });
    rerender(<ApiToolTrial api={api} />);
    environment.mockReturnValue({ activeConfig: prod });
    rerender(<ApiToolTrial api={api} />);
    expect(await screen.findByRole('button', { name: 'Test on production' })).toBeInTheDocument();
  });
});
