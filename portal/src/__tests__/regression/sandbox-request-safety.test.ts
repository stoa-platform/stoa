// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { delay, http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { MAX_BODY_BYTES, resolveTarget, sendRequest } from '../../components/testing/sendRequest';

const base = 'https://apis.example.test';
const url = `${base}/items`;
const server = setupServer();
const get = { method: 'GET' as const, path: '/items', headers: [], queryParams: [], body: '' };
const send = (signal = new AbortController().signal, timeoutMs?: number) =>
  sendRequest(base, get, signal, timeoutMs);

describe('regression/sandbox request safety', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it.each([
    'javascript:alert(1)//x',
    'file:///etc',
    'ftp://apis.example.test',
    'https://a:b@x.test',
  ])('refuses the base URL %s', (bad) =>
    expect(() => resolveTarget(bad, get)).toThrow('This request address is not allowed')
  );

  it('refuses a path that would leave the selected host', () => {
    expect(() => resolveTarget(base, { ...get, path: '@evil.test/' })).toThrow('not allowed');
    expect(() => resolveTarget(`${base}/orders`, { ...get, path: '/../admin' })).toThrow();
  });

  it('accepts a same-origin gateway prefix', () => {
    expect(resolveTarget('/api/apis/orders', get)).toBe(
      `${window.location.origin}/api/apis/orders/items`
    );
  });

  it('reports a timeout as such', async () => {
    server.use(http.get(url, () => delay('infinite')));

    expect(await send(undefined, 20)).toMatchObject({ status: 0, statusText: 'Timeout' });
  });

  it('stops reading a response that exceeds the limit', async () => {
    server.use(http.get(url, () => HttpResponse.text('a'.repeat(MAX_BODY_BYTES + 10))));
    const response = await send();

    expect(response.rawBody).toHaveLength(MAX_BODY_BYTES);
    expect(response.notice).toMatch(/truncated/);
  });

  it('describes a binary response instead of decoding it', async () => {
    const headers = { 'Content-Type': 'image/png' };
    server.use(http.get(url, () => new HttpResponse(new Uint8Array([137, 80, 0]), { headers })));
    const response = await send();

    expect(response).toMatchObject({ status: 200, body: '', size: 3 });
    expect(response.notice).toBe('Binary response (image/png) not displayed.');
  });

  it.each([401, 403, 500])('keeps a %i problem+json error readable', async (status) => {
    const headers = { 'Content-Type': 'application/problem+json' };
    server.use(http.get(url, () => new HttpResponse('{"title":"No"}', { status, headers })));

    expect(await send()).toMatchObject({ status, body: { title: 'No' } });
  });
});
