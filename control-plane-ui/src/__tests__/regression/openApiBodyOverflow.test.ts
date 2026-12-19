import { describe, expect, it } from 'vitest';
import { buildPaths, emptyResponse, emptyRow } from '@/components/openApiDraft';

const row = { ...emptyRow, method: 'POST', path: '/orders' };

describe('OpenAPI draft JSON body examples', () => {
  it('rejects a non-finite number in a request object', () => {
    expect(buildPaths([{ ...row, request: '{"amount":1e400}' }])).toBe(
      'Endpoint 1: Request example contains a non-finite number.'
    );
  });

  it('rejects a non-finite number in a nested response array', () => {
    const responses = [{ ...emptyResponse, example: '{"items":[-1e400]}' }];
    expect(buildPaths([{ ...row, responses }])).toBe(
      'Endpoint 1: Response 200 example contains a non-finite number.'
    );
  });

  it('keeps the syntax error for malformed JSON', () => {
    expect(buildPaths([{ ...row, request: '{"amount":}' }])).toBe(
      'Endpoint 1: Request example must be valid JSON.'
    );
  });

  it.each([
    { request: '{"amount":1e30}', amount: 1e30 },
    { request: '{"amount":null}', amount: null },
  ])('preserves $request', ({ request, amount }) => {
    expect(buildPaths([{ ...row, request }])).toMatchObject({
      '/orders': {
        post: {
          requestBody: { content: { 'application/json': { example: { amount } } } },
        },
      },
    });
  });
});
