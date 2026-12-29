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
const template = readFileSync(path.join(portal, 'nginx.conf.template'), 'utf8');
const runtimeWindow = window as unknown as Record<string, unknown>;
// Stands for the envsubst of the image: replaces only the variables it is given
const envsubst = `#!/bin/sh
LIST="$1" exec perl -pe 's/\\$\\{(\\w+)\\}/index($ENV{LIST}, $&) < 0 ? $& : $ENV{$1}/ge'
`;
let dir: string;

/** Runs the real entrypoint, with its absolute paths moved to a temporary folder. */
function render(env: Record<string, string>): Record<string, string> {
  // /tmp/ first: the temporary folder may itself be under /tmp
  const script = entrypoint.replaceAll('/tmp/', `${dir}/`).replaceAll('/etc/nginx', dir);
  const bin = { PATH: `${dir}/bin:${process.env.PATH}` };
  execFileSync('sh', ['-c', script], {
    env: { ...bin, ...env } as unknown as NodeJS.ProcessEnv,
    stdio: 'pipe',
  });
  const target: { __STOA_RUNTIME__?: Record<string, string> } = {};
  new Function('window', readFileSync(`${dir}/runtime-config.js`, 'utf8'))(target);
  return target.__STOA_RUNTIME__ ?? {};
}

/** What an image built with these arguments hands over to the entrypoint. */
function builtWith(args: Record<string, string>): Record<string, string> {
  const dockerfile = readFileSync(path.join(portal, 'Dockerfile'), 'utf8');
  const handed = dockerfile.matchAll(/(PORTAL_BUILD_\w+)=\$(\w+)/g);
  return Object.fromEntries([...handed].map(([, name, arg]) => [name, args[arg] ?? '']));
}

/** Origins the rendered nginx configuration lets the page call. Nothing else may differ. */
function connectSrc(): string[] {
  const list = /(?<=; connect-src )[^;]*/g;
  const rendered = readFileSync(`${dir}/conf.d/default.conf`, 'utf8');
  const others = template.replace(list, '').replace(/\$\{(API_BACKEND_URL|DNS_RESOLVER)\}/g, '');
  expect(rendered.replace(list, '')).toBe(others);
  const [origins, ...different] = new Set(rendered.match(list));
  expect(different).toEqual([]); // the same policy everywhere
  return origins.split(' ');
}

const mayCall = (url: string): boolean =>
  connectSrc()
    .map((source) => source.replace(/[.]/g, '\\.').replace('*', '[^/]+'))
    .some((source) => new RegExp(`^${source}$`).test(new URL(url).origin));

describe('regression/runtime config', () => {
  beforeEach(() => {
    vi.resetModules();
    dir = mkdtempSync(path.join(tmpdir(), 'portal-runtime-'));
    for (const name of ['bin', 'conf.d', 'custom-templates']) mkdirSync(`${dir}/${name}`);
    writeFileSync(`${dir}/custom-templates/default.conf.template`, template);
    writeFileSync(`${dir}/bin/envsubst`, envsubst, { mode: 0o755 });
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

  it.each<[string, Record<string, string>, Record<string, string>]>([
    ['set nowhere', {}, {}],
    [
      'set at startup',
      { VITE_BASE_DOMAIN: 'unused.test', VITE_API_URL: 'https://api.unused.test' },
      {
        VITE_BASE_DOMAIN: 'acme.test',
        VITE_TEST_GATEWAY_URL: 'https://gateway.other.test:8443/base',
        VITE_ERROR_TRACKING_ENDPOINT: 'https://errors.other.test/collect?project=1',
      },
    ],
    [
      'set at startup, local',
      {},
      {
        VITE_BASE_DOMAIN: 'localhost',
        VITE_API_URL: 'http://localhost:8000',
        VITE_KEYCLOAK_URL: 'http://localhost:8080',
        VITE_MCP_URL: 'http://localhost:8081',
      },
    ],
    [
      'set at build',
      {
        VITE_BASE_DOMAIN: 'built.test',
        VITE_API_URL: 'https://api.other.test',
        VITE_KEYCLOAK_URL: 'https://sso.other.test',
        VITE_MCP_URL: 'https://tools.other.test',
      },
      {},
    ],
    [
      'set at build, some replaced at startup',
      {
        VITE_BASE_DOMAIN: 'built.test',
        VITE_API_URL: 'https://api.other.test',
        VITE_KEYCLOAK_URL: 'https://auth.unused.test',
        VITE_MCP_URL: 'https://mcp.unused.test',
      },
      { VITE_KEYCLOAK_URL: 'https://sso.acme.test', VITE_MCP_URL: 'https://tools.acme.test' },
    ],
  ])('lets the page call its services, and no other host: %s', async (_name, build, startup) => {
    for (const [key, value] of Object.entries(build)) vi.stubEnv(key, value);
    runtimeWindow.__STOA_RUNTIME__ = render({ ...builtWith(build), ...startup });
    const { config } = await import('../../config');

    const { api, baseDomain, errorTracking, keycloak, mcp, testing } = config;
    const sandbox = testing.gatewayBaseUrl || `https://apis.${baseDomain}`;
    const services = [api.baseUrl, keycloak.authority, mcp.baseUrl, sandbox];
    services.push(errorTracking.endpoint);
    services.push(`https://staging-api.${baseDomain}`); // another environment, given by the API
    for (const url of services.filter(Boolean)) expect(mayCall(url), url).toBe(true);
    const others = ['api', 'auth', 'mcp'].map((name) => `https://${name}.unused.test`);
    others.push('http://localhost:9999', 'https://x.example', `https://www.${baseDomain}`);
    for (const url of others) expect(mayCall(url), url).toBe(false);
  });

  it('lets the page call the origins of CSP_CONNECT_SRC too', () => {
    render({ VITE_BASE_DOMAIN: 'acme.test', CSP_CONNECT_SRC: 'https://a.test https://*.b.test' });
    expect(connectSrc().slice(-2)).toEqual(['https://a.test', 'https://*.b.test']);
  });

  it('keeps anything but an origin out of the policy', () => {
    render({});
    const policy = connectSrc();
    const values = `https: * 'unsafe-inline' a.test /api https://a.test; https://a.test" https://$host`;
    render({ CSP_CONNECT_SRC: `${values} https://a.test|b https://a.test& https://me:pw@a.test` });
    expect(connectSrc()).toEqual(policy);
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
