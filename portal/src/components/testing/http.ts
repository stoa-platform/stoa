// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import type { RequestConfig } from './RequestBuilder';

export const verbs = ['GET', 'PUT', 'POST', 'DELETE', 'OPTIONS', 'HEAD', 'PATCH', 'TRACE'] as const;

export function supportsBody(method: (typeof verbs)[number]) {
  return !['GET', 'HEAD', 'TRACE'].includes(method);
}

export function isValidPath(path: unknown) {
  if (typeof path !== 'string' || !path.startsWith('/')) return false;
  try {
    const decoded = decodeURIComponent(path.replace(/%(?:25)+(?=2e|2f|5c)/gi, '%'));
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
  const omit = /^(authorization|cookie|proxy-authorization|x-api-key)$/i;
  const filtered = headers.filter(({ key }) => !omit.test(key.trim()));
  return { method, path, headers: filtered, queryParams, body };
}
