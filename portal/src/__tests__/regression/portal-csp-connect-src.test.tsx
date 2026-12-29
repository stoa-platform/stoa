// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { APITestingSandbox } from '../../pages/apis/APITestingSandbox';
import { createPortalEnvironmentMock, mockAPI, renderWithProviders } from '../../test/helpers';

type Settings = Record<string, string>;

const nonProduction = vi.hoisted(() => {
  const settings: Settings = {
    VITE_BASE_DOMAIN: 'acme.test',
    VITE_PORTAL_MODE: 'non-production',
    VITE_AVAILABLE_ENVIRONMENTS: 'dev, staging,prod',
  };
  Object.assign(window, { __STOA_RUNTIME__: settings }); // before the page reads its configuration
  return settings;
});
vi.mock('../../hooks/useAPIs', () => ({ useAPI: () => ({ data: mockAPI() }) }));
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => createPortalEnvironmentMock(),
}));

const portal = path.resolve(__dirname, '../../..');
const entrypoint = path.join(portal, 'docker-entrypoint.d/19-envsubst-custom.sh');

/** What the policy served by nginx lets the page call, in a container with these settings. */
function connectSrc(settings: Settings): string[] {
  const dir = mkdtempSync(path.join(tmpdir(), 'portal-csp-'));
  const script = readFileSync(entrypoint, 'utf8')
    .replaceAll('/tmp/', `${dir}/`)
    .replaceAll('/etc/nginx/conf.d/', `${dir}/`)
    .replaceAll('/etc/nginx/custom-templates/default.conf.template', 'nginx.conf.template');
  const envsubst = 'envsubst() { sed "s|[$]{CONNECT_SRC}|$CONNECT_SRC|"; }\n';
  const env = { PATH: process.env.PATH, ...settings } as unknown as NodeJS.ProcessEnv;
  execFileSync('sh', ['-c', envsubst + script], { cwd: portal, env });
  const served = readFileSync(`${dir}/default.conf`, 'utf8').match(/(?<=; connect-src )[^;]*/g);
  rmSync(dir, { recursive: true });
  const [policy, ...different] = new Set(served);
  expect(different).toEqual([]);
  return policy.split(' ').sort();
}

// The API lists these environments unless STOA_ENVIRONMENTS replaces them
const environments = [
  'https://api.acme.test',
  'https://dev-api.acme.test',
  'https://staging-api.acme.test',
];
const services = ['https://auth.acme.test', 'https://mcp.acme.test'];

const containers: [string, Settings, string[]][] = [
  [
    'a domain only',
    { VITE_BASE_DOMAIN: 'acme.test' },
    [...environments, ...services, 'https://apis.acme.test'],
  ],
  [
    'its default addresses, written out',
    {
      VITE_BASE_DOMAIN: 'acme.test',
      VITE_API_URL: 'https://api.acme.test',
      VITE_KEYCLOAK_URL: 'https://auth.acme.test',
      VITE_MCP_URL: 'https://mcp.acme.test',
    },
    [...environments, ...services, 'https://apis.acme.test'],
  ],
  [
    'addresses of its own',
    {
      VITE_BASE_DOMAIN: 'acme.test',
      VITE_API_URL: 'https://www.acme.test/api',
      VITE_KEYCLOAK_URL: 'https://sso.acme.test',
      VITE_MCP_URL: 'https://tools.acme.test',
      VITE_TEST_GATEWAY_URL: 'https://sandbox.acme.test:8443/base',
    },
    [
      ...environments,
      'https://www.acme.test',
      'https://sso.acme.test',
      'https://tools.acme.test',
      'https://sandbox.acme.test:8443',
    ],
  ],
  [
    'several sandbox environments',
    nonProduction,
    [
      ...environments,
      ...services,
      'https://apis.acme.test',
      'https://apis.dev.acme.test',
      'https://apis.staging.acme.test',
    ],
  ],
];

describe('regression/portal csp connect-src', () => {
  it.each(containers)('allows the addresses in use, and no other: %s', (_name, settings, used) => {
    expect(connectSrc(settings)).toEqual(["'self'", ...used].sort());
  });

  it.each(containers)('allows no whole scheme and no whole domain: %s', (_name, settings) => {
    const wide = connectSrc(settings).filter((source) => /^[a-z]+:$|[*]/.test(source));
    expect(wide).toEqual([]);
  });

  it('allows every address the sandbox offers', async () => {
    renderWithProviders(<APITestingSandbox />);
    const select = screen.getByLabelText('Target Environment');
    const offered: unknown[] = [];
    for (const option of within(select).getAllByRole('option')) {
      await userEvent.selectOptions(select, option);
      offered.push(screen.getByText(/^https:\/\/[^/]+$/).textContent);
    }
    expect(offered).toHaveLength(3);
    expect(connectSrc(nonProduction)).toEqual(expect.arrayContaining(offered));
  });
});
