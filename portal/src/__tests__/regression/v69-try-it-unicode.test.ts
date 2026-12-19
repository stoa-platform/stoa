// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { validateField } from '../../components/tools/TryItForm';

describe('validateField Unicode length', () => {
  it('accepts a rocket emoji when exactly one code point is required', () => {
    expect(
      validateField('🚀', { type: 'string', minLength: 1, maxLength: 1 }, true)
    ).toBeUndefined();
  });

  it('reports the minimum length when two code points are required', () => {
    expect(validateField('🚀', { type: 'string', minLength: 2 }, true)).toBe('Minimum length is 2');
  });
});
