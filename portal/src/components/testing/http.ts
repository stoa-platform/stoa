// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

export const verbs = ['GET', 'PUT', 'POST', 'DELETE', 'OPTIONS', 'HEAD', 'PATCH', 'TRACE'] as const;

export function supportsBody(method: (typeof verbs)[number]) {
  return !['GET', 'HEAD', 'TRACE'].includes(method);
}
