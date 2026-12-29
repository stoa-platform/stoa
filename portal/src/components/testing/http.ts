// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import type { RequestConfig } from './RequestBuilder';

export const verbs = ['GET', 'PUT', 'POST', 'DELETE', 'OPTIONS', 'HEAD', 'PATCH', 'TRACE'] as const;
const maxDecodePasses = 5;
const SENSITIVE_NAME =
  /^(?:set-)?cookie$|auth|token|session|tenant|api[-_]?key|secret|csrf|xsrf|passw(?:or)?d|credential/i;

export const isSensitiveName = (name: string) => SENSITIVE_NAME.test(name.trim());

/** Display only: hides sensitive values in the query or fragment of a path. */
export function maskPath(path: string) {
  return path.replace(/([?&#])([^=&#]*)=[^&#]*/g, (match, separator: string, key: string) => {
    // URLSearchParams decodes the key and, unlike decodeURIComponent, accepts a stray "%".
    const [name = ''] = new URLSearchParams(key).keys();
    return isSensitiveName(name) ? `${separator}${key}=***` : match;
  });
}

export function supportsBody(method: (typeof verbs)[number]) {
  return !['GET', 'HEAD', 'TRACE'].includes(method);
}

export function buildRequestUrl(url: string, queryParams: RequestConfig['queryParams']) {
  const params = new URLSearchParams();
  for (const { key, value, enabled } of queryParams) {
    if (enabled && key) params.append(key, value);
  }
  const query = params.toString();
  if (!query) return url;

  const [base] = url.split('#', 1);
  const separator = !base.includes('?') ? '?' : /[?&]$/.test(base) ? '' : '&';
  return base + separator + query + url.slice(base.length);
}

export function isValidPath(path: unknown) {
  if (typeof path !== 'string' || !path.startsWith('/')) return false;
  try {
    let decoded = path;
    for (let pass = 0; decoded.includes('%'); pass++) {
      if (pass >= maxDecodePasses) return false;
      decoded = decodeURIComponent(decoded);
    }
    return !/^\/\/|[\\\p{Cc}]|\/\.\.(?:[/?#]| *$)/u.test(decoded);
  } catch {
    return false;
  }
}

export function validatePrefill(input: unknown): RequestConfig | undefined {
  const { method, path, headers, queryParams, body } = (input ?? {}) as RequestConfig;
  if (!verbs.includes(method) || !isValidPath(path) || typeof body !== 'string') return;
  for (const fields of [headers, queryParams]) {
    if (!Array.isArray(fields)) return;
    for (const field of fields) {
      if (typeof field?.key !== 'string' || typeof field.value !== 'string') return;
      if (typeof field.enabled !== 'boolean') return;
    }
  }
  const keepField = ({ key }: { key: string }) => !isSensitiveName(key);
  const safePath = path.replace(/^([^?#]*)(\?[^#]*)/, (match, base: string, search: string) => {
    const params = new URLSearchParams(search);
    const toDelete = new Set<string>();
    for (const key of params.keys()) {
      if (isSensitiveName(key)) toDelete.add(key);
    }
    if (!toDelete.size) return match;
    for (const key of toDelete) params.delete(key);
    const query = params.toString();
    return query ? base + '?' + query : base;
  });
  return {
    method,
    path: safePath,
    headers: headers.filter(keepField),
    queryParams: queryParams.filter(keepField),
    body,
  };
}
