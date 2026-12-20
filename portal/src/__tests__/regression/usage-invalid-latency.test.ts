// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it, vi } from 'vitest';
import { formatLatency } from '../../services/usage';

vi.mock('../../services/api', () => ({ apiClient: {} }));

describe('regression/usage latency', () => {
  it.each<[number, string]>([
    [NaN, '—'],
    [Infinity, '—'],
    [-1, '—'],
    [0, '0ms'],
    [1000, '1.00s'],
  ])('formats %s as %s', (ms, expected) => {
    expect(formatLatency(ms)).toBe(expected);
  });
});
