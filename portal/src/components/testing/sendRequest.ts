// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { buildRequestUrl, isValidPath, supportsBody } from './http';
import type { RequestConfig } from './RequestBuilder';
import type { ResponseData } from './ResponseViewer';

export const REQUEST_TIMEOUT_MS = 30_000;
export const MAX_BODY_BYTES = 1024 * 1024;

const TEXTUAL = /^text\/|[/+](json|xml|yaml|javascript|x-www-form-urlencoded|graphql|x-ndjson)\b/i;

/** Final URL of a request. Throws unless it stays on the selected http(s) host and prefix. */
export function resolveTarget(
  baseUrl: string,
  { path, queryParams }: Pick<RequestConfig, 'path' | 'queryParams'>
): string {
  const base = new URL(baseUrl, window.location.origin);
  const target = isValidPath(path)
    ? new URL(buildRequestUrl(base.href.replace(/\/$/, '') + path, queryParams))
    : null;
  if (
    !target ||
    !/^https?:$/.test(base.protocol) ||
    base.username ||
    base.password ||
    target.origin !== base.origin ||
    !target.pathname.startsWith(base.pathname)
  ) {
    throw new Error('This request address is not allowed');
  }
  return target.href;
}

async function readBody(response: Response) {
  const contentType = response.headers.get('content-type')?.split(';')[0].trim() ?? '';
  const isText = !contentType || TEXTUAL.test(contentType);
  const chunks: Uint8Array<ArrayBuffer>[] = [];
  let size = 0;
  let truncated = false;
  const reader = response.body?.getReader();
  while (reader) {
    const { done, value } = await reader.read();
    if (done) break;
    const kept = value.slice(0, MAX_BODY_BYTES - size);
    size += kept.length;
    if (isText) chunks.push(kept);
    if (kept.length < value.length) {
      truncated = true;
      void reader.cancel().catch(() => undefined); // may never settle: do not wait
      break;
    }
  }
  const rawBody = await new Blob(chunks).text();
  let body: unknown = rawBody;
  if (!truncated && /[/+]json$/i.test(contentType)) {
    try {
      body = rawBody.trim() ? JSON.parse(rawBody) : null;
    } catch {
      body = rawBody;
    }
  }
  const notice = !isText
    ? `Binary response (${contentType}) not displayed.`
    : truncated
      ? 'Response truncated: only the first 1 MB is shown.'
      : undefined;
  return { body, rawBody, size, notice };
}

/** Sends one sandbox request. Never rejects: failures come back as a status 0 response. */
export async function sendRequest(
  baseUrl: string,
  request: RequestConfig,
  signal: AbortSignal,
  timeoutMs = REQUEST_TIMEOUT_MS
): Promise<ResponseData> {
  const start = performance.now();
  const controller = new AbortController();
  const abort = () => controller.abort();
  signal.addEventListener('abort', abort);
  if (signal.aborted) abort();
  const timer = setTimeout(abort, timeoutMs);
  try {
    const response = await fetch(resolveTarget(baseUrl, request), {
      method: request.method,
      headers: Object.fromEntries(
        request.headers.filter((h) => h.enabled && h.key).map((h) => [h.key, h.value])
      ),
      body: supportsBody(request.method) && request.body ? request.body : undefined,
      credentials: 'include',
      signal: controller.signal,
    });
    return {
      status: response.status,
      statusText: response.statusText,
      headers: Object.fromEntries(response.headers),
      ...(await readBody(response)),
      timing: { total: performance.now() - start },
    };
  } catch (error) {
    const [statusText, message] = signal.aborted
      ? ['Cancelled', 'You cancelled this request. The server may still have processed it.']
      : controller.signal.aborted
        ? ['Timeout', `No complete response after ${timeoutMs / 1000} seconds.`]
        : ['Network Error', (error as Error).message || 'Failed to make request'];
    return {
      status: 0,
      statusText,
      headers: {},
      body: null,
      timing: { total: performance.now() - start },
      error: message,
    };
  } finally {
    clearTimeout(timer);
    signal.removeEventListener('abort', abort);
  }
}
