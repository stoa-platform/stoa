// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { buildPaths, emptyParameter, emptyRow } from '../openApiDraft';

function draftWithInteger(example: string) {
  return buildPaths([
    {
      ...emptyRow,
      path: '/orders',
      parameters: [{ ...emptyParameter, name: 'limit', type: 'integer', example }],
    },
  ]);
}

describe('regression/CAB-3209', () => {
  it.each(['1.0000000000000001', '10000000000000001e-16'])(
    'rejects %s even when JSON parsing rounds it to an integer',
    (example) => {
      expect(draftWithInteger(example)).toBe('Endpoint 1: Example for limit must be an integer.');
    }
  );

  it.each([
    ['1.00', 1],
    ['1.20e1', 12],
    ['120e-1', 12],
  ])('accepts %s as the integer %i', (example, expected) => {
    expect(draftWithInteger(example)).toMatchObject({
      '/orders': { get: { parameters: [{ example: expected }] } },
    });
  });

  it('rejects integers outside the safe range', () => {
    expect(draftWithInteger('9007199254740993')).toBe(
      'Endpoint 1: Example for limit is outside the safe integer range.'
    );
  });

  it('rejects nonzero values that underflow to zero', () => {
    expect(draftWithInteger('1e-400')).toBe('Endpoint 1: Example for limit underflows to zero.');
  });
});
