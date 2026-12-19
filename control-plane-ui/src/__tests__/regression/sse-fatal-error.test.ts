// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { openEventStream } from '../../services/http/sse';
import { server } from '../../test/mocks/server';

const endpoint = `${config.api.baseUrl}/v1/events/stream/tenant-a`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/sse-fatal-error', () => {
  it('reports a fatal response only once', async ({ onTestFinished }) => {
    server.use(http.get(endpoint, () => new HttpResponse(null, { status: 403 })));
    const onError = vi.fn();
    const stream = openEventStream('tenant-a', undefined, { onMessage: vi.fn(), onError });
    onTestFinished(() => stream.close());

    await vi.waitFor(() => expect(onError).toHaveBeenCalled());
    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith(new Error('SSE rejected: 403'));
  });

  it('reports a transient response and retries the stream', async ({ onTestFinished }) => {
    server.use(
      http.get(endpoint, () => new HttpResponse(null, { status: 503 }), { once: true }),
      http.get(endpoint, () => HttpResponse.text('data: ready\n\n'))
    );
    const onError = vi.fn();
    const onOpen = vi.fn();
    const stream = openEventStream('tenant-a', undefined, { onMessage: vi.fn(), onError, onOpen });
    onTestFinished(() => stream.close());

    await vi.waitFor(() => expect(onOpen).toHaveBeenCalled(), { timeout: 3000 });
    expect(onError).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledWith(new Error('SSE transient failure: 503'));
  });
});
