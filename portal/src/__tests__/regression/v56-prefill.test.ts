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
      'client-api-key',
      'Client-Secret',
      'X-CsRf',
      'xsrf_id',
    ].map((key) => ({ key, value: 'sample', enabled: true }));
    const first = { key: 'edition', value: '2', enabled: true };
    const last = { key: 'language', value: 'en', enabled: false };

    expect(validatePrefill({ ...base, [field]: [first, ...omitted, last] })).toEqual({
      ...base,
      [field]: [first, last],
    });
  });
});
