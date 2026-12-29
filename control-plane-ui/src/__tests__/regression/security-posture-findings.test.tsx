// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: findings that cannot be read must not look like a clean security posture.
 *
 * Root cause: a failed findings request left an empty list behind, which the screen turned into
 * "0" open findings, a score of 100 and a "Passing" compliance status.
 */
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { SecurityPostureDashboard } from '../../pages/SecurityPosture/SecurityPostureDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

const base = `${config.api.baseUrl}/v1`;
const severities = ['critical', 'high', 'medium', 'low'];

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

/** Serves the findings, or refuses them when `findings` is null. Every other source is healthy. */
function serve(findings: object[] | null) {
  server.use(
    http.get(`${base}/security/:tenant/findings`, () =>
      findings
        ? HttpResponse.json({ findings, total: findings.length })
        : HttpResponse.json({ detail: 'refused' }, { status: 403 })
    ),
    http.get(`${base}/audit/:tenant/security`, () => HttpResponse.json({ events: [], total: 0 })),
    http.get(`${base}/admin/governance/drift`, () =>
      HttpResponse.json({ total_drifted: 0, entities: [] })
    ),
    http.get(`${base}/security/:tenant/token-binding`, () => HttpResponse.json({ label: 'Any' })),
    http.get(`${base}/security/:tenant/scans`, () => HttpResponse.json({ scans: [] }))
  );
}

const card = async (label: string) => within(await screen.findByLabelText(label));

async function expectUnavailable() {
  for (const label of ['Open Findings', 'Compliance', 'Security Score']) {
    expect(await (await card(label)).findByText('—')).toBeVisible();
    expect((await card(label)).getByText('Unavailable')).toBeVisible();
  }
  for (const severity of severities) {
    expect(screen.getByTestId(`severity-card-${severity}`)).toHaveTextContent(/—Unavailable$/);
  }
  expect(screen.queryByText('No open security findings')).toBeNull();
  expect(screen.queryByText('Passing')).toBeNull();
}

describe('regression/security-posture-findings', () => {
  it('shows neither a zero, a score nor a status when the findings are refused', async () => {
    serve(null);
    renderWithProviders(<SecurityPostureDashboard />);

    await expectUnavailable();
  });

  it('drops the previous findings when a refresh is refused', async () => {
    serve([{ id: 'f-1', severity: 'high', rule_name: 'Open port', scanner: 'trivy' }]);
    renderWithProviders(<SecurityPostureDashboard />);
    expect(await screen.findByText('Open port')).toBeVisible();
    expect((await card('Open Findings')).getByText('0 critical, 1 high')).toBeVisible();

    serve(null);
    await userEvent.click(screen.getByRole('button', { name: 'Refresh' }));

    await expectUnavailable();
    expect(screen.queryByText('Open port')).toBeNull();
  });

  it.each([
    ['no findings', { total: 0 }],
    ['null findings', { findings: null, total: 0 }],
    ['findings that are not a list', { findings: {}, total: 0 }],
    ['no content', null],
  ])('does not read a successful answer with %s as zero', async (_case, answer) => {
    serve([]);
    server.use(http.get(`${base}/security/:tenant/findings`, () => HttpResponse.json(answer)));
    renderWithProviders(<SecurityPostureDashboard />);

    await expectUnavailable();
  });

  it('keeps a real absence of findings as zero', async () => {
    serve([]);
    renderWithProviders(<SecurityPostureDashboard />);

    expect((await card('Open Findings')).getByText('0')).toBeVisible();
    expect((await card('Compliance')).getByText('Passing')).toBeVisible();
    expect(screen.getByText('100')).toBeVisible();
    expect(screen.getByText('No open security findings')).toBeVisible();
    for (const severity of severities) {
      expect(screen.getByTestId(`severity-card-${severity}`)).toHaveTextContent(/0open findings$/);
    }
  });
});
