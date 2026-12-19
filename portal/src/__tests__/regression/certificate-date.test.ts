// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { formatCertificateDate } from '../../services/certificateValidator';

describe('formatCertificateDate', () => {
  it.each(['', 'bad-date'])('returns an em dash for %j', (input) => {
    expect(formatCertificateDate(input)).toBe('—');
  });

  it('includes the year for a valid date', () => {
    expect(formatCertificateDate('2026-06-15T12:00:00Z')).toContain('2026');
  });
});
