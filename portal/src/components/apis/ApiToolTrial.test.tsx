// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it } from 'vitest';
import { config } from '../../config';
import { mockAPI, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';
import { ApiToolTrial } from './ApiToolTrial';

const api = mockAPI({ id: 'payments', name: 'Payments', tenantId: 'acme' });
const inputSchema = { type: 'object', properties: { id: { type: 'string' } } };
const tool = (name: string, extra = {}) => ({ name, description: name, inputSchema, ...extra });
const list = (tools: unknown) =>
  server.use(http.get('*/mcp/v1/tools', () => HttpResponse.json(tools as never)));
const mode = { portal: config.portalMode, confirm: config.testing.requireSandboxConfirmation };

describe('ApiToolTrial', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    config.portalMode = 'non-production';
  });
  afterEach(() => {
    server.resetHandlers();
    config.portalMode = mode.portal;
    config.testing.requireSandboxConfirmation = mode.confirm;
  });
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

  it('finds the single tool of an API that is not split by operation', async () => {
    list([tool('payments', { annotations: { title: 'Payments' } })]);
    renderWithProviders(<ApiToolTrial api={api} />);

    expect(await screen.findByRole('region', { name: 'Try payments' })).toBeInTheDocument();
  });

  it.each([
    ['another title', { annotations: { title: 'Payments of someone else' } }],
    ['another tenant', { tenant_id: 'other' }],
  ])('ignores a tool with the same name but %s', async (_case, extra) => {
    list([tool('payments', extra)]);
    renderWithProviders(<ApiToolTrial api={api} />);

    expect(await screen.findByText(/No tool is available to you/)).toBeInTheDocument();
  });

  it('reports a load failure and retries', async () => {
    server.use(http.get('*/mcp/v1/tools', () => new HttpResponse(null, { status: 503 })));
    renderWithProviders(<ApiToolTrial api={api} />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load the tools');

    list([tool('acme:payments:get_payment')]);
    fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
    expect(await screen.findByRole('button', { name: 'Invoke Tool' })).toBeEnabled();
  });

  it('shows the form on production only after an explicit confirmation', async () => {
    config.portalMode = 'production';
    config.testing.requireSandboxConfirmation = true;
    list([tool('acme:payments:get_payment')]);
    renderWithProviders(<ApiToolTrial api={api} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Test on production' }));
    expect(screen.queryByRole('button', { name: 'Invoke Tool' })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole('checkbox'));
    fireEvent.click(screen.getByRole('button', { name: /I Understand/ }));

    await waitFor(() => expect(screen.getByRole('button', { name: 'Invoke Tool' })).toBeEnabled());
  });
});
