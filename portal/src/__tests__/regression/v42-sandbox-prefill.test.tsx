// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { validatePrefill } from '../../components/testing/http';

describe('regression/v42-sandbox-prefill', () => {
  const base = { method: 'GET', path: '/books/A%2FB', headers: [], queryParams: [], body: '' };
  const paths = ['https://a', '//a', '/\\', '/\n', '/..', '/%2E.', '/%252e.', '/x%2f..%2f', '/%'];
  const malformed = [{ method: 'OTHER' }, { headers: [null] }, { queryParams: {} }, { body: 1 }];
  const cases = [...malformed, ...paths.map((path) => ({ path }))];
  it.each(cases)('ignores %j', (p) => expect(validatePrefill({ ...base, ...p })).toBeUndefined());

  it('keeps the encoded path and only ordinary headers', () => {
    const keys = ['X-Edition', 'authorization', 'COOKIE', 'Proxy-Authorization', 'x-Api-Key'];
    const headers = keys.map((key) => ({ key, value: '1', enabled: true }));
    expect(validatePrefill({ ...base, headers })).toEqual({ ...base, headers: [headers[0]] });
  });
});
