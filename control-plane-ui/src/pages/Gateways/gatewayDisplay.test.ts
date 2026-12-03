// @vitest-environment node

import { describe, expect, it } from 'vitest';
import type { GatewayInstance } from '../../types';
import { deploymentLabel, deploymentModeValue, externalUrl } from './gatewayDisplay';

describe('gateway deployment display', () => {
  describe('deploymentLabel', () => {
    it.each<[string, Partial<GatewayInstance>, string | null]>([
      ['uses the edge deployment mode', { deployment_mode: 'edge', mode: 'proxy' }, 'Edge'],
      [
        'uses the sidecar deployment mode',
        { deployment_mode: 'sidecar', mode: 'proxy' },
        'Sidecar',
      ],
      [
        'labels a remote agent with a K3s public hostname as Link K8s',
        {
          deployment_mode: 'connect',
          public_url: 'https://gateway-k3s.example.com',
          tags: ['remote-agent'],
        },
        'Link K8s',
      ],
      [
        'labels a Link public hostname as Link VPS',
        { deployment_mode: 'connect', public_url: 'https://gateway-link.example.com' },
        'Link VPS',
      ],
      [
        'recognizes a Link runtime from its sidecar mode',
        { deployment_mode: 'connect', mode: 'sidecar' },
        'STOA Link',
      ],
      [
        'recognizes a Link runtime from its sidecar gateway type',
        { deployment_mode: 'connect', gateway_type: 'stoa_sidecar' },
        'STOA Link',
      ],
      [
        'recognizes a Link runtime from the remote-agent tag',
        { deployment_mode: 'connect', tags: ['remote-agent'] },
        'STOA Link',
      ],
      [
        'labels a Connect runtime without a Link signal as Connect VPS',
        { deployment_mode: 'connect', public_url: 'https://gateway-k3s.example.com' },
        'Connect VPS',
      ],
      ['uses the label for a known runtime mode', { mode: 'proxy' }, 'Proxy'],
      [
        'preserves an unrecognized runtime mode',
        { mode: 'custom-runtime' as GatewayInstance['mode'] },
        'custom-runtime',
      ],
      ['returns null without a runtime or deployment mode', {}, null],
    ])('%s', (_name, gateway, expected) => {
      expect(deploymentLabel(gateway as GatewayInstance)).toBe(expected);
    });
  });

  describe('deploymentModeValue', () => {
    it.each<[string, Partial<GatewayInstance>, string | null]>([
      [
        'uses sidecar for Sidecar mode on a generic STOA gateway',
        { mode: 'sidecar', gateway_type: 'stoa', deployment_mode: 'edge' },
        'sidecar',
      ],
      [
        'uses sidecar for the Sidecar gateway type in Edge MCP mode',
        { mode: 'edge-mcp', gateway_type: 'stoa_sidecar', deployment_mode: 'edge' },
        'sidecar',
      ],
      ['uses edge for Edge MCP mode', { mode: 'edge-mcp', deployment_mode: 'connect' }, 'edge'],
      [
        'uses edge for the Edge MCP gateway type',
        { gateway_type: 'stoa_edge_mcp', deployment_mode: 'connect' },
        'edge',
      ],
      ['uses connect for Connect mode', { mode: 'connect', deployment_mode: 'edge' }, 'connect'],
      ['falls back to deployment_mode', { mode: 'proxy', deployment_mode: 'sidecar' }, 'sidecar'],
      ['returns null for an omitted deployment mode', { mode: 'proxy' }, null],
      ['returns null for an explicit null deployment mode', { deployment_mode: null }, null],
    ])('%s', (_name, gateway, expected) => {
      expect(deploymentModeValue(gateway as GatewayInstance)).toBe(expected);
    });
  });
});

describe('externalUrl', () => {
  it.each([undefined, null, 42, false, {}, '', ' \t\n '])(
    'returns null for empty or non-URL input %j',
    (value) => {
      expect(externalUrl(value)).toBeNull();
    }
  );

  it.each(['example.com/api', '//example.com/api', 'ftp://example.com/api'])(
    'returns null for %s without an HTTP(S) scheme',
    (baseUrl) => {
      const gateway: Partial<GatewayInstance> = { base_url: baseUrl };

      expect(externalUrl(gateway.base_url)).toBeNull();
    }
  );

  it.each([
    'http://localhost:8080/api',
    'http://127.0.0.1:8080/api',
    'http://0.0.0.0:8080/api',
    'https://example.svc/api',
    'https://example.cluster.local/api',
    'https://example.svc.cluster.local/api',
  ])('returns null for the internal URL %s', (baseUrl) => {
    const gateway: Partial<GatewayInstance> = { base_url: baseUrl };

    expect(externalUrl(gateway.base_url)).toBeNull();
  });

  it('trims surrounding whitespace from a public HTTPS URL', () => {
    const gateway: Partial<GatewayInstance> = { base_url: '  https://example.com/api \n' };

    expect(externalUrl(gateway.base_url)).toBe('https://example.com/api');
  });
});
