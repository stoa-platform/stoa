import { describe, expect, it } from 'vitest';
import { formatRelativeTime } from '../../utils/format';

describe('formatRelativeTime', () => {
  it.each(['', 'not-a-date'])('returns an em dash for %j', (input) => {
    expect(formatRelativeTime(input)).toBe('—');
  });
});
