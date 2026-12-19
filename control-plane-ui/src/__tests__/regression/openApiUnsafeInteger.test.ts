import { describe, expect, it } from 'vitest';
import { buildPaths, emptyParameter, emptyRow } from '@/components/openApiDraft';

function draftWithExample(type: string, example: string) {
  return buildPaths([
    {
      ...emptyRow,
      path: '/orders',
      parameters: [{ ...emptyParameter, name: 'id', type, example }],
    },
  ]);
}

describe('OpenAPI draft parameter examples', () => {
  it.each(['9007199254740993', '-9007199254740993', '1e400'])(
    'rejects %s outside the safe integer range',
    (example) => {
      expect(draftWithExample('integer', example)).toBe(
        'Endpoint 1: Example for id is outside the safe integer range.'
      );
    }
  );

  it('keeps the type error for fractional integer examples', () => {
    expect(draftWithExample('integer', '1.5')).toBe(
      'Endpoint 1: Example for id must match type integer.'
    );
  });

  it.each([
    ['integer', '9007199254740991', Number.MAX_SAFE_INTEGER],
    ['integer', '-9007199254740991', Number.MIN_SAFE_INTEGER],
    ['string', '9007199254740993', '9007199254740993'],
    ['number', '9007199254740992', 2 ** 53],
  ])('preserves %s example %s', (type, example, expected) => {
    expect(draftWithExample(type, example)).toMatchObject({
      '/orders': { get: { parameters: [{ example: expected }] } },
    });
  });
});
