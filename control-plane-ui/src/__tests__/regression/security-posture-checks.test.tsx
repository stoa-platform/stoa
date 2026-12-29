// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { SecurityPostureDashboard } from '../../pages/SecurityPosture/SecurityPostureDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

// One healthy answer per source, with the field names of the API contract.
const healthy = {
  '/security/:tenant/findings': { findings: [], total: 0 },
  '/audit/:tenant/security': { events: [], total: 1, summary: { auth_failure: 1 } },
  '/admin/governance/drift': { total_entities: 1, total_drifted: 0, entities: [] },
  '/security/:tenant/token-binding': { label: 'Any', mtls_enforced: true, dpop_enforced: true },
  '/security/:tenant/scans': { scans: [] },
};
type Path = keyof typeof healthy;

const refused = () => HttpResponse.json({ detail: 'refused' }, { status: 403 });

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function serve(changed: Partial<Record<Path, object | typeof refused>> = {}) {
  server.use(
    ...(Object.keys(healthy) as Path[]).map((path) => {
      const answer = changed[path] ?? healthy[path];
      return http.get(`${config.api.baseUrl}/v1${path}`, () =>
        answer === refused ? refused() : HttpResponse.json(answer)
      );
    })
  );
}

const check = async (label: string) =>
  within((await screen.findByText(label)).closest('li') as HTMLElement);
const card = async (label: string) => within(await screen.findByLabelText(label));

describe('regression/security-posture-checks', () => {
  it('never reports audit logging or PII masking as passed: no API provides them', async () => {
    serve();
    renderWithProviders(<SecurityPostureDashboard />);

    for (const label of ['Audit logging enabled', 'PII masking active']) {
      expect((await check(label)).getByText('Unavailable')).toBeVisible();
      expect((await check(label)).queryByText('Passed')).toBeNull();
    }
    for (const label of ['mTLS enforcement', 'DPoP token binding', 'Auth policy active']) {
      expect((await check(label)).getByText('Passed')).toBeInTheDocument();
    }
  });

  it('drops the previous values when the sources can no longer be read', async () => {
    serve();
    renderWithProviders(<SecurityPostureDashboard />);
    expect((await check('mTLS enforcement')).getByText('Passed')).toBeInTheDocument();

    serve({
      '/audit/:tenant/security': refused,
      '/admin/governance/drift': refused,
      '/security/:tenant/token-binding': refused,
    });
    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }));

    for (const label of ['Auth Failures (24h)', 'Config Drift']) {
      expect(await (await card(label)).findByText('—')).toBeVisible();
      expect((await card(label)).getByText('Unavailable')).toBeVisible();
    }
    expect(screen.getAllByRole('listitem')).toHaveLength(6);
    expect(screen.queryByText('Passed')).toBeNull();
    expect(screen.queryByText('Failed')).toBeNull();
  });

  it('does not take a missing authentication failure count for zero', async () => {
    serve({
      '/audit/:tenant/security': { events: [], total: 3, summary: { 'data.accessed': 3 } },
    });
    renderWithProviders(<SecurityPostureDashboard />);

    expect((await card('Auth Failures (24h)')).getByText('Unavailable')).toBeVisible();
    expect((await check('Auth policy active')).getByText('Unavailable')).toBeVisible();
  });

  it('reads the drift that the API reports', async () => {
    const item = { entity_id: 'a-1', entity_name: 'orders-api', drift_type: 'stale', detail: '' };
    serve({
      '/admin/governance/drift': {
        total_entities: 1,
        total_drifted: 60,
        entities: [{ entity_type: 'api_catalog', total: 90, drifted: 60, items: [item] }],
      },
    });
    renderWithProviders(<SecurityPostureDashboard />);

    expect((await card('Config Drift')).getByText('60')).toBeVisible();
    expect((await check('No config drift')).getByText('Failed')).toBeInTheDocument();
    expect(screen.getByText('orders-api')).toBeVisible();
    expect(screen.getByText('api_catalog')).toBeVisible();
  });

  it('keeps a real zero as zero', async () => {
    serve();
    renderWithProviders(<SecurityPostureDashboard />);

    expect((await card('Config Drift')).getByText('0')).toBeVisible();
    expect((await check('No config drift')).getByText('Passed')).toBeInTheDocument();
  });
});
