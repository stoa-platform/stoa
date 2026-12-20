// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { validatePrefill } from '../../components/testing/http';

describe('sandbox request prefill', () => {
  const base = { method: 'GET', path: '/books/A%2FB', headers: [], queryParams: [], body: '' };

  it.each([
    '/books/%25%32%65%25%32%65/chapter',
    '/%25%32%46books',
    '/books/%25%35%43',
    '/books/%25250A',
    '/books/%25',
    '/books/%25ZZ',
    '/books/%25C3',
  ])('rejects disallowed paths and malformed encodings after decoding %s', (path) => {
    expect(validatePrefill({ ...base, path })).toBeUndefined();
  });

  it('accepts five decoding passes but rejects a sixth', () => {
    const path = `/books/A%${'25'.repeat(4)}2FB`;
    expect(validatePrefill({ ...base, path })).toEqual({ ...base, path });
    expect(validatePrefill({ ...base, path: encodeURI(path) })).toBeUndefined();
  });

  it('keeps the original path and ordinary headers in order', () => {
    const keys = [
      'Content-Type',
      'X-AuTh-User',
      'Access-ToKeN',
      'X-Edition',
      '  SeSSion-Id  ',
      'X-TeNaNt-Name',
      'Accept',
    ];
    const headers = keys.map((key) => ({ key, value: 'sample', enabled: true }));
    expect(validatePrefill({ ...base, headers })).toEqual({
      ...base,
      headers: [headers[0], headers[3], headers[6]],
    });
  });
});
