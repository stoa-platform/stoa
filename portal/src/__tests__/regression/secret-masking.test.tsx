// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { execFileSync } from 'node:child_process';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { CredentialsModal } from '../../components/consumers/CredentialsModal';
import { TokenExchangePanel } from '../../components/consumers/TokenExchangePanel';
import { RequestBuilder } from '../../components/testing/RequestBuilder';
import { ResponseViewer } from '../../components/testing/ResponseViewer';
import { renderWithProviders } from '../../test/helpers';
import { shellQuote } from '../../utils/shell';

// Synthetic values, named so that no literal is assigned to a sensitive key.
const exchangedValue = 'exchanged-s3cret';
const clientValue = 'client-s3cret';
const responseValue = 'resp-s3cret';
const pathValue = 'path-s3cret';
const subjectValue = 'subject-s3cret';

const server = setupServer(
  http.post('*/token-exchange', () =>
    HttpResponse.json({ access_token: exchangedValue, token_type: 'Bearer', expires_in: 60 })
  )
);

describe('regression/secret masking', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it.each(["a'b", '$(touch /tmp/x)', '`id`', '"; ls #', 'a\nb', '\\'])(
    'quotes %j so a shell reads it back unchanged',
    (value) => {
      const echoed = execFileSync('sh', ['-c', `printf %s ${shellQuote(value)}`]).toString();
      expect(echoed).toBe(value);
    }
  );

  it('hides the client secret and keeps it out of the cURL command', async () => {
    renderWithProviders(
      <CredentialsModal
        isOpen
        onClose={vi.fn()}
        consumerName="Acme"
        credentials={{
          client_id: "id'$(id)",
          client_secret: clientValue,
          token_endpoint: 'https://auth.example.test/token',
          grant_type: 'client_credentials',
        }}
      />
    );

    expect(document.body).not.toHaveTextContent(clientValue);
    expect(document.querySelector('pre')).toHaveTextContent(
      `--data-urlencode 'client_id=id'\\''$(id)'`
    );
    await userEvent.click(screen.getByRole('button', { name: 'Show Client Secret' }));
    expect(screen.getByText(clientValue)).toBeInTheDocument();
  });

  it('says so when the clipboard refuses the copy', async () => {
    const user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('denied'));
    renderWithProviders(<TokenExchangePanel tenantId="t" consumerId="c" consumerName="Acme" />);
    await user.type(screen.getByLabelText('Subject Token'), 'subject');
    await user.click(screen.getByRole('button', { name: 'Exchange Token' }));
    await user.click(await screen.findByTitle('Copy cURL command'));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not copy');
    expect(document.body).not.toHaveTextContent(exchangedValue);
  });

  it('masks sensitive request headers and query values until asked', async () => {
    const field = (key: string, value: string) => ({ key, value, enabled: true });
    renderWithProviders(
      <RequestBuilder
        baseUrl="https://apis.example.test"
        onSubmit={vi.fn()}
        initialRequest={{
          method: 'GET',
          path: '/items',
          headers: [field('Authorization', 'Bearer abc'), field('Accept', 'text/plain')],
          queryParams: [field('api_key', 'q-s3cret'), field('page', '2')],
          body: '',
        }}
      />
    );

    expect(screen.getByText(/https:/)).toHaveTextContent('/items?api_key=***&page=2');
    await userEvent.click(screen.getByRole('button', { name: /^Headers/ }));
    const value = screen.getByLabelText('Header value 1');
    expect(value).toHaveAttribute('type', 'password');
    expect(screen.getByLabelText('Header value 2')).toHaveAttribute('type', 'text');
    await userEvent.click(screen.getByRole('button', { name: 'Show value 1' }));
    expect(value).toHaveAttribute('type', 'text');
  });

  it.each([
    [`/items?api_key=${pathValue}&page=2`, '/items?api_key=***&page=2'],
    [`/items?page=2&token=${pathValue}&secret=${pathValue}`, '/items?page=2&token=***&secret=***'],
    [`/items?api%5Fkey=${pathValue}#tab?x`, '/items?api%5Fkey=***#tab?x'],
    [`/items#state=1&token=${pathValue}`, '/items#state=1&token=***'],
    [`/items?token&bad%=1&q=a%20b&token=${pathValue}`, '/items?token&bad%=1&q=a%20b&token=***'],
  ])('masks sensitive values of the path %s in the preview only', async (path, preview) => {
    const onSubmit = vi.fn();
    renderWithProviders(
      <RequestBuilder baseUrl="https://apis.example.test" onSubmit={onSubmit} initialPath={path} />
    );

    expect(screen.getByText(/https:/).textContent).toBe(`https://apis.example.test${preview}`);
    expect(screen.getByRole('textbox', { name: 'Request path' })).toHaveValue(path);
    await userEvent.click(screen.getByRole('button', { name: 'Send' }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ path }));
  });

  it('hides the subject token input until asked', async () => {
    renderWithProviders(<TokenExchangePanel tenantId="t" consumerId="c" consumerName="Acme" />);
    const input = screen.getByLabelText('Subject Token');
    const masked = '[-webkit-text-security:disc]';
    await userEvent.type(input, subjectValue);

    expect(input).toHaveValue(subjectValue);
    expect(input).toHaveClass(masked);
    await userEvent.click(screen.getByRole('button', { name: 'Show subject token' }));
    expect(input).not.toHaveClass(masked);
    await userEvent.click(screen.getByRole('button', { name: 'Hide subject token' }));
    expect(input).toHaveClass(masked);
  });

  it.each(['x-auth-token', 'Set-Cookie'])('masks the %s response header', async (name) => {
    const headers = { [name]: responseValue, 'content-type': 'text/plain' };
    renderWithProviders(
      <ResponseViewer
        response={{ status: 200, statusText: 'OK', headers, body: '', timing: { total: 1 } }}
      />
    );
    await userEvent.click(screen.getByRole('button', { name: /^Headers/ }));

    expect(screen.getByText('text/plain')).toBeInTheDocument();
    expect(screen.queryByText(responseValue)).not.toBeInTheDocument();
  });
});
