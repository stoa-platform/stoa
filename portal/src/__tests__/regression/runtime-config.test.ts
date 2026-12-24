// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const portal = path.resolve(__dirname, '../../..');
const entrypoint = readFileSync(
  path.join(portal, 'docker-entrypoint.d/19-envsubst-custom.sh'),
  'utf8'
);
const runtimeWindow = window as unknown as Record<string, unknown>;
let dir: string;

/** Runs the real entrypoint, with its absolute paths moved to a temporary folder. */
function render(env: Record<string, string>): Record<string, string> {
  // /tmp/ first: the temporary folder may itself be under /tmp
  const script = entrypoint.replaceAll('/tmp/', `${dir}/`).replaceAll('/etc/nginx', dir);
  const bin = { PATH: `${dir}/bin:${process.env.PATH}` };
  execFileSync('sh', ['-c', script], { env: { ...bin, ...env } as unknown as NodeJS.ProcessEnv });
  const target: { __STOA_RUNTIME__?: Record<string, string> } = {};
  new Function('window', readFileSync(`${dir}/runtime-config.js`, 'utf8'))(target);
  return target.__STOA_RUNTIME__ ?? {};
}

describe('regression/runtime config', () => {
  beforeEach(() => {
    vi.resetModules();
    dir = mkdtempSync(path.join(tmpdir(), 'portal-runtime-'));
    for (const name of ['bin', 'conf.d', 'custom-templates']) mkdirSync(`${dir}/${name}`);
    writeFileSync(`${dir}/custom-templates/default.conf.template`, '');
    writeFileSync(`${dir}/bin/envsubst`, '#!/bin/sh\ncat\n', { mode: 0o755 });
  });
  afterEach(() => {
    rmSync(dir, { recursive: true, force: true });
    delete runtimeWindow.__STOA_RUNTIME__;
    vi.unstubAllEnvs();
  });

  it.each(['a"; alert(1); "', 'back\\slash', '</script><script>', 'line\nbreak', "it's"])(
    'emits %j as inert text',
    (value) => {
      expect(render({ VITE_APP_TITLE: value }).VITE_APP_TITLE).toBe(value.replace('\n', ''));
      expect(readFileSync(`${dir}/runtime-config.js`, 'utf8')).not.toContain('</script');
    }
  );

  it.each(['tr', 'sed'])('stops instead of publishing an empty value when %s fails', (command) => {
    writeFileSync(`${dir}/bin/${command}`, '#!/bin/sh\nexit 1\n', { mode: 0o755 });
    expect(() => render({ VITE_API_URL: 'https://api.acme.test' })).toThrow();
    expect(existsSync(`${dir}/runtime-config.js`)).toBe(false);
  });

  it('emits every key the portal reads, and nothing else', () => {
    const source = readFileSync(path.join(portal, 'src/config.ts'), 'utf8');
    const read = new Set(source.match(/VITE_[A-Z0-9_]+/g));
    read.delete('VITE_APP_VERSION'); // identifies the build, not the deployment

    const emitted = render({ VITE_SECRET_THING: 'never', DB_PASSWORD: 'never' });
    expect(Object.keys(emitted).sort()).toEqual([...read].sort());
    expect(Object.values(emitted).join('')).toBe('');
  });

  it('honours flags, numbers and lists set at startup', async () => {
    runtimeWindow.__STOA_RUNTIME__ = {
      VITE_ENABLE_MARKETPLACE: 'false',
      VITE_API_TIMEOUT: '5000',
      VITE_AVAILABLE_ENVIRONMENTS: 'dev, staging',
      VITE_APP_TITLE: 'Acme',
    };
    const { config } = await import('../../config');

    expect(config.features.enableMarketplace).toBe(false);
    expect(config.features.enableFavorites).toBe(true);
    expect(config.api.timeout).toBe(5000);
    expect(config.testing.availableEnvironments).toEqual(['dev', 'staging']);
    expect(config.app.title).toBe('Acme');
  });

  it('derives every service URL from the runtime domain, over URLs frozen at build', async () => {
    vi.stubEnv('VITE_API_URL', 'https://api.gostoa.dev');
    vi.stubEnv('VITE_KEYCLOAK_URL', 'https://auth.gostoa.dev');
    runtimeWindow.__STOA_RUNTIME__ = {
      VITE_BASE_DOMAIN: 'acme.test',
      VITE_MCP_URL: 'https://tools.acme.test',
    };
    const { config } = await import('../../config');

    expect(config.api.baseUrl).toBe('https://api.acme.test');
    expect(config.keycloak.authority).toBe('https://auth.acme.test/realms/stoa');
    expect(config.mcp.baseUrl).toBe('https://tools.acme.test');
  });

  it('asks for confirmation before production tests unless told otherwise', async () => {
    const { config } = await import('../../config');
    expect(config.testing.requireSandboxConfirmation).toBe(true);
  });

  it('freezes no deployment URL in the image or the page', () => {
    const files = [
      'Dockerfile',
      'index.html',
      'src/pages/service-accounts/ServiceAccountsPage.tsx',
    ];
    files.push('src/components/subscriptions/ExportConfigModal.tsx');
    for (const file of files) {
      expect(readFileSync(path.join(portal, file), 'utf8'), file).not.toMatch(
        /https:\/\/[a-z]+\.gostoa\.dev/
      );
    }
  });
});
