import { describe, expect, it } from 'vitest';
import { buildPaths, emptyParameter, emptyRow } from '@/components/openApiDraft';

function draftWithExample(type: string, example: string) {
  return buildPaths([
    {
      ...emptyRow,
      path: '/orders',
      parameters: [{ ...emptyParameter, name: 'amount', type, example }],
    },
  ]);
}

describe('OpenAPI parameter example underflow', () => {
  it.each([
    ['number', '1e-400'],
    ['integer', '-0.1E-400'],
  ])('rejects %s example %s that underflows to zero', (type, example) => {
    expect(draftWithExample(type, example)).toBe(
      'Endpoint 1: Example for amount underflows to zero.'
    );
  });

  it.each([
    ['number', '0e-400', 0],
    ['integer', '-0.00E-400', -0],
    ['number', '5e-324', Number.MIN_VALUE],
    ['string', '1e-400', '1e-400'],
  ])('preserves %s example %s', (type, example, expected) => {
    expect(draftWithExample(type, example)).toMatchObject({
      '/orders': { get: { parameters: [{ example: expected }] } },
    });
  });
});
