// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { afterEach, describe, expect, it, vi } from 'vitest';
import { buildTraceparent } from './traceparent';

const traceId = '4BF92F3577B34DA6A3CE929D0E0E4736';

describe('buildTraceparent', () => {
  afterEach(() => vi.restoreAllMocks());

  it('AC1: normalizes both IDs in a sampled W3C version 00 header', () => {
    const header = buildTraceparent(traceId, '00F067AA0BA902B7');
    expect(header).toBe('00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01');
    expect(header).toHaveLength(55);
  });

  it.each(['', '0'.repeat(32), 'a'.repeat(31), 'b'.repeat(33), 'g'.repeat(32), traceId + ' '])(
    'AC2: rejects invalid trace ID "%s" before generating a span',
    (id) => {
      const random = vi.spyOn(crypto, 'getRandomValues');
      expect(buildTraceparent(id)).toBeNull();
      expect(random).not.toHaveBeenCalled();
    }
  );

  it.each([undefined, '', '0'.repeat(16), 'f'.repeat(15), 'a'.repeat(17), 'z'.repeat(16)])(
    'AC3: replaces span %s and retries an all-zero draw',
    (spanId) => {
      const random = vi
        .spyOn(crypto, 'getRandomValues')
        .mockImplementationOnce((bytes) => bytes)
        .mockImplementationOnce((bytes) => {
          (bytes as Uint8Array).set([0, 1, 2, 3, 10, 11, 254, 255]);
          return bytes;
        });
      expect(buildTraceparent(traceId, spanId)).toBe(
        '00-4bf92f3577b34da6a3ce929d0e0e4736-000102030a0bfeff-01'
      );
      expect(random).toHaveBeenCalledTimes(2);
    }
  );
});
