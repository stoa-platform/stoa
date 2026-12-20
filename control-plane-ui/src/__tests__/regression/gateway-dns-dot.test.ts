// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { externalUrl } from '../../pages/Gateways/gatewayDisplay';

describe('externalUrl with a trailing DNS dot', () => {
  it('filters localhost with a port', () => {
    expect(externalUrl('http://localhost.:8080')).toBeNull();
  });

  it('filters a service hostname', () => {
    expect(externalUrl('https://api.svc.')).toBeNull();
  });

  it('preserves the trailing dot on an external URL', () => {
    const url = 'https://api.example.';
    expect(externalUrl(url)).toBe(url);
  });
});
