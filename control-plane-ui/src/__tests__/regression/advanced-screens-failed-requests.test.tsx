// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: chat, execution, prospect and LLM cost screens must not show a failed request
 * as zero.
 *
 * Root cause: failed requests were coerced with `?? 0`, `'$0.00'` or an empty list, so an
 * unreachable API read as "0 conversations", "0%" errors or "No LLM providers configured".
 *
 * Invariant: a failed request shows a placeholder, a loaded zero stays a zero, and an older answer
 * does not outlive a failed refresh.
 */
import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { AdminProspects } from '../../pages/AdminProspects';
import { ChatUsageDashboard } from '../../pages/ChatUsageDashboard';
import { ExecutionViewDashboard } from '../../pages/ExecutionView/ExecutionViewDashboard';
import { LLMCostDashboard } from '../../pages/LLMCost/LLMCostDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('cpi-admin') }));

const TENANT = '*/v1/tenants/:tenant';
const down = () => HttpResponse.json({ detail: 'down' }, { status: 503 });

/** Answers each path with its body, or with a 503 when `bodies` is null. */
function mockApi(paths: Record<string, object>, up: boolean) {
  server.use(
    ...Object.entries(paths).map(([path, body]) =>
      http.get(path, () => (up ? HttpResponse.json(body) : down()))
    )
  );
}

const card = async (label: string) => within(await screen.findByLabelText(label));

const CHAT = {
  [`${TENANT}/chat/usage/tenant`]: {
    sources: [],
    total_tokens: 0,
    total_conversations: 0,
    total_messages: 0,
    unique_users: 0,
  },
  [`${TENANT}/chat/usage/budget`]: { usage_percent: 0, tenant_tokens_today: 0, daily_budget: 100 },
  [`${TENANT}/chat/usage/models`]: { models: [], total_conversations: 0 },
};
const CHAT_CARDS = ['Total Tokens', 'Conversations', 'Messages', 'Active Users'];

const EXECUTIONS = {
  [`${TENANT}/executions/taxonomy`]: {
    items: [],
    total_errors: 0,
    total_executions: 0,
    error_rate: 0,
  },
  [`${TENANT}/executions`]: { items: [], total: 0, page: 1, page_size: 20 },
};

const PROSPECTS = {
  '*/v1/admin/prospects/metrics': {
    total_invited: 0,
    total_active: 0,
    by_status: { converted: 0 },
    nps: { promoters: 0, passives: 0, detractors: 0, nps_score: 0 },
  },
  '*/v1/admin/prospects': { data: [], meta: { total: 0, page: 1, limit: 25 } },
};

const LLM = {
  [`${TENANT}/llm/providers`]: [],
  [`${TENANT}/llm/budget`]: {
    monthly_limit_usd: 100,
    current_spend_usd: 0,
    alert_threshold_pct: 80,
    usage_pct: 0,
    remaining_usd: 100,
    is_over_budget: false,
  },
  [`${TENANT}/llm/usage/timeseries`]: { points: [], period: 'month', step: '1d' },
  [`${TENANT}/llm/usage/providers`]: { providers: [], period: 'month' },
  [`${TENANT}/llm/usage`]: {
    total_cost_usd: 0,
    input_tokens: 0,
    output_tokens: 0,
    avg_cost_per_request: 0,
    cache_read_cost_usd: 0,
    cache_write_cost_usd: 0,
  },
};
const LLM_CARDS = ['Current Spend', 'Active Providers', 'Budget Usage'];

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/advanced-screens-failed-requests', () => {
  it('Chat Usage tells a failed request apart from no conversation', async () => {
    mockApi(CHAT, true);
    renderWithProviders(<ChatUsageDashboard />);

    for (const label of CHAT_CARDS) expect((await card(label)).getByText('0')).toBeVisible();
    expect(screen.getByText('No token usage data for this period.')).toBeVisible();
    expect(screen.getByText('No conversations yet.')).toBeVisible();

    mockApi(CHAT, false);
    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));

    expect(await screen.findByText('Token usage is unavailable.')).toBeVisible();
    expect(screen.getByText('Model distribution is unavailable.')).toBeVisible();
    for (const label of CHAT_CARDS) {
      expect((await card(label)).getByText('—')).toBeVisible();
      expect((await card(label)).getByText('Unavailable')).toBeVisible();
    }
    expect(screen.queryByText('Daily Budget')).toBeNull();
  });

  it.each([
    [false, 'Executions are unavailable', ['—', '—', '—', '—']],
    [true, 'No executions found', ['0', '0', '0', '0%']],
  ])('Execution View with the API up=%s shows "%s"', async (up, message, values) => {
    mockApi(EXECUTIONS, up);
    renderWithProviders(<ExecutionViewDashboard />);

    expect(await screen.findByText(message)).toBeVisible();
    const stats = ['Total Calls', 'Success', 'Errors', 'Error Rate'];
    await waitFor(() =>
      expect(
        stats.map((name) => screen.getByText(name, { selector: 'p' }).nextSibling?.textContent)
      ).toEqual(values)
    );
  });

  it.each([
    [false, '— prospects', ['—Unavailable', '—Unavailable', '—Unavailable', '—Unavailable']],
    [true, '0 prospects', ['00 active', '00 converted', '—from first visit', '—0 promoters']],
  ])('Prospects with the API up=%s shows "%s"', async (up, count, values) => {
    mockApi(PROSPECTS, up);
    renderWithProviders(<AdminProspects />);

    expect(await screen.findByText('Invites')).toBeVisible();
    expect(await screen.findByText(count)).toBeVisible();
    expect(
      ['Invites', 'Active', 'Avg Time to Tool', 'NPS Score'].map((title) =>
        screen.getByText(title).parentElement?.textContent?.slice(title.length)
      )
    ).toEqual(values);
  });

  it('LLM Cost tells a failed request apart from no spend and no provider', async () => {
    mockApi(LLM, true);
    renderWithProviders(<LLMCostDashboard />);

    expect((await card('Current Spend')).getByText('$0.00')).toBeVisible();
    expect((await card('Active Providers')).getByText('0')).toBeVisible();
    expect((await card('Budget Usage')).getByText('0%')).toBeVisible();
    expect(screen.getByText('No LLM providers configured for this tenant.')).toBeVisible();
    expect(screen.getByTestId('usage-cards')).toBeVisible();

    mockApi(LLM, false);
    fireEvent.click(screen.getByTestId('refresh-btn'));

    expect(await screen.findByText('LLM providers are unavailable.')).toBeVisible();
    for (const label of LLM_CARDS) expect((await card(label)).getByText('N/A')).toBeVisible();
    expect(screen.getByLabelText('Current Spend').innerHTML).not.toContain('text-green-500');
    expect(screen.queryByTestId('usage-cards')).toBeNull();
  });
});
