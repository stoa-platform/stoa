// @vitest-environment node
import { describe, expect, it } from 'vitest';
import type { GatewayInstance } from '../../types';
import { displayUrl, gatewayUrls } from './gatewayDisplay';

describe('gateway URL display', () => {
  const publicUrl = 'https://example.com/runtime';
  const targetUrl = 'https://example.com/target';
  const uiUrl = 'https://example.com/console';
  const baseUrl = 'https://example.com/admin';
  const internalBaseUrl = 'http://localhost:8080/admin';

  it.each(['http', 'https'])('displayUrl removes the %s prefix', (protocol) => {
    expect(displayUrl(`${protocol}://example.com/runtime`)).toBe('example.com/runtime');
  });

  it('displayUrl uses a placeholder for null', () => {
    expect(displayUrl(null)).toBe('--');
  });

  it('gatewayUrls prefers top-level fields over endpoint aliases', () => {
    const gateway = {
      public_url: publicUrl,
      target_gateway_url: targetUrl,
      ui_url: uiUrl,
      base_url: baseUrl,
      endpoints: {
        publicUrl: 'https://example.com/other-runtime',
        targetUrl: 'https://example.com/other-target',
        console_url: 'https://example.com/other-console',
        admin_url: 'https://example.com/other-admin',
      },
    } as GatewayInstance;

    expect(gatewayUrls(gateway)).toEqual({
      publicUrl,
      targetUrl,
      uiUrl,
      baseUrl,
      primaryUrl: publicUrl,
    });
  });

  it.each([
    ['publicUrl', 'publicUrl', publicUrl],
    ['runtime_url', 'publicUrl', publicUrl],
    ['console_url', 'uiUrl', uiUrl],
    ['targetUrl', 'targetUrl', targetUrl],
    ['admin_url', 'baseUrl', baseUrl],
    ['base_url', 'baseUrl', baseUrl],
  ] as const)('gatewayUrls resolves the %s endpoint alias', (alias, field, url) => {
    const gateway = { endpoints: { [alias]: url } } as GatewayInstance;

    expect(gatewayUrls(gateway)[field]).toBe(url);
  });

  it.each([
    {
      source: 'public URL',
      fields: {
        public_url: publicUrl,
        target_gateway_url: targetUrl,
        ui_url: uiUrl,
        base_url: baseUrl,
      },
      expected: publicUrl,
    },
    {
      source: 'target URL',
      fields: { target_gateway_url: targetUrl, ui_url: uiUrl, base_url: baseUrl },
      expected: targetUrl,
    },
    { source: 'UI URL', fields: { ui_url: uiUrl, base_url: baseUrl }, expected: uiUrl },
    { source: 'external base URL', fields: { base_url: baseUrl }, expected: baseUrl },
    { source: 'raw base URL', fields: { base_url: internalBaseUrl }, expected: internalBaseUrl },
  ])('gatewayUrls selects the $source as primaryUrl', ({ fields, expected }) => {
    expect(gatewayUrls(fields as GatewayInstance).primaryUrl).toBe(expected);
  });
});
