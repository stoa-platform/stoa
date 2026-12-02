// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { formatCompactNumber, formatNumber, formatRelativeTime } from './format';

describe('formatNumber', () => {
  it.each([
    [0, '0'],
    [999, '999'],
    [1_000, '1.0k'],
    [1_500, '1.5k'],
    [1_000_000, '1.0M'],
    [1_500_000, '1.5M'],
  ])('formats %i as %s', (value, expected) => {
    expect(formatNumber(value)).toBe(expected);
  });
});

describe('formatCompactNumber', () => {
  it.each([
    [999, '999'],
    [1_234, '1.2K'],
    [1_000_000, '1M'],
  ])('formats %i as %s', (value, expected) => {
    expect(formatCompactNumber(value)).toBe(expected);
  });
});

describe('formatRelativeTime', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-15T12:00:00Z'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    ['2026-01-15T11:59:01Z', 'just now'],
    ['2026-01-15T11:59:00Z', '1m ago'],
    ['2026-01-15T11:01:00Z', '59m ago'],
    ['2026-01-15T11:00:00Z', '1h ago'],
    ['2026-01-14T13:00:00Z', '23h ago'],
    ['2026-01-14T12:00:00Z', '1d ago'],
    ['2026-01-09T12:00:00Z', '6d ago'],
  ])('formats %s as %s', (timestamp, expected) => {
    expect(formatRelativeTime(timestamp)).toBe(expected);
  });

  it('uses the local date format starting at seven days ago', () => {
    const timestamp = '2026-01-08T12:00:00Z';

    expect(formatRelativeTime(timestamp)).toBe(new Date(timestamp).toLocaleDateString());
  });
});
