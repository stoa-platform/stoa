// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/**
 * Regression test: the Chat Usage and LLM Cost pages must show the figures of the selected period.
 *
 * Root cause: changing the period sent new requests without dropping the pending ones, so a late
 * answer for the previous period replaced the figures of the selected one.
 */
import { act, fireEvent, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { ChatUsageDashboard } from '../../pages/ChatUsageDashboard';
import { LLMCostDashboard } from '../../pages/LLMCost/LLMCostDashboard';
import { apiService } from '../../services/api';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const TENANT = '*/v1/tenants/:tenant';
const COSTS: Record<string, number> = { month: 720, hour: 1, day: 24 };

/** A promise that stays pending until `open` is called. */
function gate() {
  let open!: () => void;
  const opened = new Promise<void>((resolve) => (open = resolve));
  return { opened, open };
}

/** Each page starts on its default period, then goes to `older` and on to `newer`. */
const PAGES = [
  {
    name: 'Chat Usage',
    page: <ChatUsageDashboard />,
    path: `${TENANT}/chat/usage/tenant`,
    param: 'days',
    answer: (days: string) => ({ sources: [], total_tokens: Number(days) * 10 }),
    request: () => vi.spyOn(apiService, 'getChatUsageTenant'),
    card: 'Total Tokens',
    initial: '70',
    older: { period: '1', figure: '10' },
    newer: { period: '30', figure: '300' },
  },
  {
    name: 'LLM Cost',
    page: <LLMCostDashboard />,
    path: `${TENANT}/llm/usage`,
    param: 'period',
    answer: (period: string) => ({
      total_cost_usd: COSTS[period],
      input_tokens: 0,
      output_tokens: 0,
      avg_cost_per_request: 0,
      cache_read_cost_usd: 0,
      cache_write_cost_usd: 0,
    }),
    request: () => vi.spyOn(apiService, 'getLlmUsage'),
    card: 'Total Cost',
    initial: '$720.0000',
    older: { period: 'hour', figure: '$1.0000' },
    newer: { period: 'day', figure: '$24.0000' },
  },
];

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
});
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

describe.each(PAGES)('regression/usage-period-race: $name', (scenario) => {
  /** Selects both periods and holds their answers until `release` is called with a period. */
  async function selectBothPeriods() {
    const { older, newer, param } = scenario;
    const gates = new Map([older, newer].map(({ period }) => [period, gate()]));
    server.use(
      http.get(scenario.path, async ({ request }) => {
        const period = new URL(request.url).searchParams.get(param) ?? '';
        await gates.get(period)?.opened;
        return HttpResponse.json(scenario.answer(period));
      }),
      http.get(`${TENANT}/*`, () => HttpResponse.json({ detail: 'down' }, { status: 503 }))
    );
    const request = scenario.request();
    renderWithProviders(scenario.page);
    expect(await screen.findByText(scenario.initial)).toBeVisible();
    fireEvent.click(screen.getByTestId(`period-${older.period}`));
    fireEvent.click(screen.getByTestId(`period-${newer.period}`));

    const calls = [older.period, newer.period];
    return (period: string) =>
      act(async () => {
        gates.get(period)?.open();
        await request.mock.results[1 + calls.indexOf(period)].value;
      });
  }
  const figure = async () => within(await screen.findByLabelText(scenario.card));

  it('ignores the previous period when its answer comes last', async () => {
    const { older, newer } = scenario;
    const release = await selectBothPeriods();

    await release(newer.period);
    expect((await figure()).getByText(newer.figure)).toBeVisible();
    await release(older.period);
    expect((await figure()).getByText(newer.figure)).toBeVisible();
  });

  it('keeps waiting for the selected period when the previous one answers first', async () => {
    const { older, newer } = scenario;
    const release = await selectBothPeriods();

    await release(older.period);
    expect(screen.queryByText(older.figure)).toBeNull();
    await release(newer.period);
    expect((await figure()).getByText(newer.figure)).toBeVisible();
  });
});
