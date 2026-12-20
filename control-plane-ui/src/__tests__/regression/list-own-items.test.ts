import { describe, expect, it } from 'vitest';

import { extractList } from '@/services/http/payload';

describe('extractList', () => {
  it('rejects inherited items', () => {
    const data = Object.create({ items: [1] });
    expect(() => extractList(data, 'apis')).toThrow(/Unexpected apis/);
  });

  it('returns items defined directly on the response', () => {
    expect(extractList({ items: [1] }, 'apis')).toEqual([1]);
  });
});
