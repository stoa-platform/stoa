// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { isCertificateExpiringSoon } from '../../pages/consumerExpiry';

describe('regression/consumer certificate expiry window', () => {
  const nowMs = Date.parse('2026-01-01T00:00:00.000Z');

  it.each([
    ['12 hours remaining', '2026-01-01T12:00:00.000Z', true],
    ['1 ms remaining', '2026-01-01T00:00:00.001Z', true],
    ['expiring now', '2026-01-01T00:00:00.000Z', false],
    ['already expired', '2025-12-31T23:59:59.999Z', false],
    ['exactly 90 days remaining', '2026-04-01T00:00:00.000Z', true],
    ['90 days and 1 ms remaining', '2026-04-01T00:00:00.001Z', false],
  ])('active certificate (%s)', (_, expiry, expected) => {
    const consumer = { certificate_status: 'active', certificate_not_after: expiry };
    expect(isCertificateExpiringSoon(consumer, nowMs)).toBe(expected);
  });

  it('excludes a revoked certificate within the window', () => {
    const consumer = {
      certificate_status: 'revoked',
      certificate_not_after: '2026-01-15T00:00:00.000Z',
    };
    expect(isCertificateExpiringSoon(consumer, nowMs)).toBe(false);
  });
});
