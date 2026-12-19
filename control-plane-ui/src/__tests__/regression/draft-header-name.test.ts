import { describe, expect, it } from 'vitest';
import { buildPaths, emptyParameter, emptyRow } from '@/components/openApiDraft';

function draftWithHeader(name: string) {
  return buildPaths([
    {
      ...emptyRow,
      path: '/orders',
      parameters: [{ ...emptyParameter, location: 'header', name }],
    },
  ]);
}

describe('OpenAPI draft header names', () => {
  it('rejects a name containing a space', () => {
    expect(draftWithHeader('X Trace')).toBe('Endpoint 1: Invalid header name.');
  });

  it('preserves a hyphenated name', () => {
    expect(draftWithHeader('X-Trace')).toMatchObject({
      '/orders': { get: { parameters: [{ in: 'header', name: 'X-Trace' }] } },
    });
  });
});
