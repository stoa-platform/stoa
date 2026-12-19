// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { validatePrefill } from '../../components/testing/http';

describe('sandbox request prefill', () => {
  const base = { method: 'GET', path: '/books', headers: [], queryParams: [], body: '' };

  it.each(['headers', 'queryParams'])('filters sensitive names from %s', (field) => {
    const omitted = [
      '  CoOkIe  ',
      'X-Api-Key',
      'Authorization',
      'access_token',
      'Session-Id',
      'X-Tenant',
      'apiKey',
      'api_key',
      'client-api-key',
      'Client-Secret',
      'X-CsRf',
      'xsrf_id',
      'X-Password',
      'passwd',
      'Credentials',
    ].map((key) => ({ key, value: 'sample', enabled: true }));
    const first = { key: 'edition', value: '2', enabled: true };
    const last = { key: 'language', value: 'en', enabled: false };

    expect(validatePrefill({ ...base, [field]: [first, ...omitted, last] })).toEqual({
      ...base,
      [field]: [first, last],
    });
  });

  it.each([
    ['/a%2Fb?x=1&api%5Fkey=a&x=2&PassWd=b#ref', '/a%2Fb?x=1&x=2#ref'],
    ['/a?token=a&token=b&password=c&credential=d', '/a'],
    ['/a?q=a%20b#ref', '/a?q=a%20b#ref'],
  ])('filters query parameters in %s', (path, expected) => {
    expect(validatePrefill({ ...base, path })?.path).toBe(expected);
  });
});
