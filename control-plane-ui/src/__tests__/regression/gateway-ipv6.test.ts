// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { externalUrl } from '../../pages/Gateways/gatewayDisplay';

describe('externalUrl with IPv6 gateway URLs', () => {
  it('filters the loopback address with a port', () => {
    expect(externalUrl('http://[::1]:8080')).toBeNull();
  });

  it('filters the unspecified address', () => {
    expect(externalUrl('http://[::]')).toBeNull();
  });

  it('preserves other IPv6 URLs including the path', () => {
    const url = 'https://[2001:db8::1]/api';
    expect(externalUrl(url)).toBe(url);
  });
});
