// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import type { RequestConfig } from './RequestBuilder';

export const verbs = ['GET', 'PUT', 'POST', 'DELETE', 'OPTIONS', 'HEAD', 'PATCH', 'TRACE'] as const;
const maxDecodePasses = 5;

export function supportsBody(method: (typeof verbs)[number]) {
  return !['GET', 'HEAD', 'TRACE'].includes(method);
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
  const omit = /^(?:cookie|x-api-key)$|auth|token|session|tenant|api-?key|secret|csrf|xsrf/i;
  const keepField = ({ key }: { key: string }) => !omit.test(key.trim());
  return {
    method,
    path,
    headers: headers.filter(keepField),
    queryParams: queryParams.filter(keepField),
    body,
  };
}
