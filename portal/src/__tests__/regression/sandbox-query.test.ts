// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { expect, it } from 'vitest';
import { buildRequestUrl } from '../../components/testing/http';

it.each([
  ['/items?sort=id', '/items?sort=id&q=a+b'],
  ['/items?', '/items?q=a+b'],
  ['/items?sort=id&', '/items?sort=id&q=a+b'],
  ['/items#tab?x', '/items?q=a+b#tab?x'],
  ['/items?sort=id#tab', '/items?sort=id&q=a+b#tab'],
])('appends query parameters to %s', (url, expected) => {
  expect(buildRequestUrl(url, [{ key: 'q', value: 'a b', enabled: true }])).toBe(expected);
});
