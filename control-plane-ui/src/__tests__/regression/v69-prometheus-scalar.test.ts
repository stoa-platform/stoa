// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0
import { expect, it } from 'vitest';
import { scalarValue } from '../../hooks/usePrometheus';

it.each([
  ['12ms', null],
  ['1e', null],
  ['1e2', 100],
  ['Infinity', Infinity],
])('scalarValue parses "%s" as %s', (input, expected) => {
  expect(scalarValue([{ metric: {}, value: [0, input] }])).toBe(expected);
});
