// @vitest-environment node

import { describe, expect, it } from 'vitest';
import type { GatewayInstance } from '../../types';
import {
  deploymentLabel,
  deploymentModeValue,
  displayUrl,
  externalUrl,
  gatewayExternalLinks,
  gatewayUrls,
  targetLabel,
  topologyLabel,
  type GatewayUrls,
} from './gatewayDisplay';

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
      ['labels Edge MCP mode', { mode: 'edge-mcp' }, 'Edge MCP'],
      ['labels sidecar mode without a deployment mode', { mode: 'sidecar' }, 'STOA Link'],
      ['labels proxy mode', { mode: 'proxy' }, 'Proxy'],
      ['labels shadow mode', { mode: 'shadow' }, 'Shadow'],
      ['labels connect mode without a deployment mode', { mode: 'connect' }, 'Connect'],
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

  it('rejects a malformed URL even with an HTTPS scheme', () => {
    expect(externalUrl('https://example.com:invalid/api')).toBeNull();
  });

  it('trims surrounding whitespace from a public HTTPS URL', () => {
    const gateway: Partial<GatewayInstance> = { base_url: '  https://example.com/api \n' };

    expect(externalUrl(gateway.base_url)).toBe('https://example.com/api');
  });
});

describe('gateway target, topology, and external links', () => {
  describe('targetLabel', () => {
    it.each<[string, Partial<GatewayInstance>, string]>([
      ['labels STOA', { target_gateway_type: 'stoa' }, 'STOA'],
      ['labels Kong', { target_gateway_type: 'kong' }, 'Kong'],
      ['labels webMethods', { target_gateway_type: 'webmethods' }, 'webMethods'],
      ['labels Gravitee', { target_gateway_type: 'gravitee' }, 'Gravitee'],
      ['labels Agent Gateway', { target_gateway_type: 'agentgateway' }, 'Agent Gateway'],
      [
        'preserves an unknown target',
        { target_gateway_type: 'custom-gateway' as GatewayInstance['target_gateway_type'] },
        'custom-gateway',
      ],
      ['falls back for an omitted target', {}, 'Default target'],
      ['falls back for an explicit null target', { target_gateway_type: null }, 'Default target'],
    ])('%s', (_name, gateway, expected) => {
      expect(targetLabel(gateway as GatewayInstance, 'Default target')).toBe(expected);
    });
  });

  describe('topologyLabel', () => {
    it.each<[string, Partial<GatewayInstance>, string | null]>([
      ['labels native edge', { topology: 'native-edge' }, 'Native edge'],
      ['labels a remote agent', { topology: 'remote-agent' }, 'Remote link'],
      ['labels a same-pod sidecar', { topology: 'same-pod' }, 'Same-pod sidecar'],
      [
        'preserves an unknown topology',
        { topology: 'custom-topology' as GatewayInstance['topology'] },
        'custom-topology',
      ],
      ['returns null for an omitted topology', {}, null],
      ['returns null for an explicit null topology', { topology: null }, null],
    ])('%s', (_name, gateway, expected) => {
      expect(topologyLabel(gateway as GatewayInstance)).toBe(expected);
    });
  });

  describe('gatewayExternalLinks', () => {
    const runtime = { label: 'Runtime', href: 'https://example.com/runtime' };
    const ui = { label: 'Third-party UI', href: 'https://example.com/ui' };
    const target = { label: 'Target', href: 'https://example.com/target' };
    const urls: GatewayUrls = {
      publicUrl: runtime.href,
      uiUrl: ui.href,
      targetUrl: target.href,
      baseUrl: null,
      primaryUrl: runtime.href,
    };

    it.each<[string, Partial<GatewayUrls>, { label: string; href: string }[]]>([
      ['keeps distinct links in Runtime, Third-party UI, Target order', {}, [runtime, ui, target]],
      ['drops null hrefs', { publicUrl: null, targetUrl: null }, [ui]],
      [
        'returns no links when all three hrefs are null',
        { publicUrl: null, uiUrl: null, targetUrl: null },
        [],
      ],
      [
        'keeps Runtime when all three hrefs match',
        { uiUrl: runtime.href, targetUrl: runtime.href },
        [runtime],
      ],
      [
        'keeps Runtime over a matching Third-party UI and retains a distinct Target',
        { uiUrl: runtime.href },
        [runtime, target],
      ],
      [
        'keeps Runtime over a matching Target without moving Third-party UI',
        { targetUrl: runtime.href },
        [runtime, ui],
      ],
      ['keeps Third-party UI over a matching Target', { targetUrl: ui.href }, [runtime, ui]],
    ])('%s', (_name, overrides, expected) => {
      const links = gatewayExternalLinks({ ...urls, ...overrides });

      expect(links.map(({ label, href }) => ({ label, href }))).toEqual(expected);
    });
  });
});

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
    ['public_url', 'publicUrl', publicUrl],
    ['publicUrl', 'publicUrl', publicUrl],
    ['public', 'publicUrl', publicUrl],
    ['runtime_url', 'publicUrl', publicUrl],
    ['runtimeUrl', 'publicUrl', publicUrl],
    ['external_url', 'publicUrl', publicUrl],
    ['ui_url', 'uiUrl', uiUrl],
    ['uiUrl', 'uiUrl', uiUrl],
    ['console_url', 'uiUrl', uiUrl],
    ['consoleUrl', 'uiUrl', uiUrl],
    ['web_ui_url', 'uiUrl', uiUrl],
    ['webUiUrl', 'uiUrl', uiUrl],
    ['target_gateway_url', 'targetUrl', targetUrl],
    ['targetGatewayUrl', 'targetUrl', targetUrl],
    ['target_url', 'targetUrl', targetUrl],
    ['targetUrl', 'targetUrl', targetUrl],
    ['admin_url', 'baseUrl', baseUrl],
    ['adminUrl', 'baseUrl', baseUrl],
    ['admin', 'baseUrl', baseUrl],
    ['base_url', 'baseUrl', baseUrl],
    ['baseUrl', 'baseUrl', baseUrl],
  ] as const)('gatewayUrls resolves the %s endpoint alias', (alias, field, url) => {
    const gateway = { endpoints: { [alias]: url } } as GatewayInstance;

    expect(gatewayUrls(gateway)[field]).toBe(url);
  });

  it('gatewayUrls falls back to usable endpoints when top-level URLs are invalid', () => {
    const gateway: Partial<GatewayInstance> = {
      public_url: internalBaseUrl,
      target_gateway_url: 'example.com/target',
      ui_url: ' ',
      base_url: '',
      endpoints: {
        publicUrl: ' ',
        runtime_url: publicUrl,
        targetUrl,
        console_url: uiUrl,
        admin_url: baseUrl,
      },
    };

    expect(gatewayUrls(gateway as GatewayInstance)).toEqual({
      publicUrl,
      targetUrl,
      uiUrl,
      baseUrl,
      primaryUrl: publicUrl,
    });
  });

  it('gatewayUrls excludes internal endpoints from the display links', () => {
    const gateway = {
      endpoints: {
        publicUrl: 'https://example.svc',
        targetUrl: 'https://example.cluster.local',
        console_url: 'http://localhost',
      },
    } as GatewayInstance;

    expect(gatewayUrls(gateway)).toEqual({
      publicUrl: null,
      targetUrl: null,
      uiUrl: null,
      baseUrl: null,
      primaryUrl: null,
    });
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
