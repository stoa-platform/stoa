import { describe, expect, it } from 'vitest';
import { errorDetail, errorMessage } from './errors';

const refused = Object.assign(new Error('Request failed'), {
  response: { data: { detail: 'Name already used' } },
});

describe('caught errors', () => {
  it('reads the message and the reason given by the API', () => {
    expect(errorMessage(refused)).toBe('Request failed');
    expect(errorDetail(refused)).toBe('Name already used');
  });

  it('has no reason for an error without a response', () => {
    expect(errorMessage(new Error('Network down'))).toBe('Network down');
    expect(errorDetail(new Error('Network down'))).toBeUndefined();
  });

  it.each([null, undefined, 'text', {}])('has neither for %j', (value) => {
    expect(errorMessage(value)).toBeUndefined();
    expect(errorDetail(value)).toBeUndefined();
  });
});
