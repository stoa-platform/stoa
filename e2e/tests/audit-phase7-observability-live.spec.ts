// CAB-1988. Run against a private audit stack after the traffic phase.
// STOA_AUDIT_TRACE_ID is the W3C trace ID of that request, never a credential.
import { randomUUID } from 'node:crypto';
import { mkdir, writeFile } from 'node:fs/promises';
import { homedir } from 'node:os';
import { join } from 'node:path';
import { expect, test, type Page, type Response } from '@playwright/test';

const evidenceRun = new Date().toISOString().replaceAll(':', '-');
const dashboard = '/observability/live-calls';
const transactions = '/v1/monitoring/transactions';
const tempo = process.env.STOA_TEMPO_URL || 'http://localhost:3200';

interface TraceRow {
  id: string;
  trace_id: string;
}

// The OpenSearch adapter normalizes OTLP names for gateway requests.
// See control-plane-api/src/services/monitoring_service.py (_OTEL_TO_UI_SPAN_NAME).
const requestNames: Record<string, string> = {
  'http.request': 'http_request',
  'proxy.dynamic': 'routing',
  'mcp.tools.call': 'mcp_tool_call',
  'mcp.tools.list': 'mcp_discovery',
  'upstream.call': 'backend_call',
};

interface TempoBatch {
  scopeSpans?: { spans: { traceId: string; name: string }[] }[];
  instrumentationLibrarySpans?: TempoBatch['scopeSpans'];
}

async function liveResponse(response: Response) {
  expect(response.status()).toBe(200);
  const body = await response.json();
  expect(body.demo_mode).toBe(false);
  expect(['opensearch', 'tempo']).toContain(body.source);
  expect(JSON.stringify(body).includes('generateDemoTraces')).toBe(false);
  return body;
}

async function openCalls(page: Page, route = '') {
  const [response] = await Promise.all([
    page.waitForResponse((r) => {
      const url = new URL(r.url());
      return (
        r.request().method() === 'GET' &&
        url.pathname === transactions &&
        (url.searchParams.get('route') ?? '') === route
      );
    }),
    page.goto(route ? dashboard + '?route=' + encodeURIComponent(route) : dashboard),
  ]);
  return liveResponse(response);
}

async function capture(page: Page, name: string) {
  const screenshot = await page.screenshot({
    fullPage: true,
    mask: [
      page.locator('header, aside, nav, input, pre, code'),
      page
        .getByRole('button', { name: 'Back to Live Calls' })
        .locator('xpath=../following-sibling::div[1]'),
      page.getByRole('heading', { name: 'Request / Response', exact: true }).locator('../..'),
      page.getByRole('heading', { name: 'Trace Context', exact: true }).locator('..'),
      page.getByRole('button', { name: /^View trace / }),
    ],
  });
  expect(screenshot.byteLength).toBeGreaterThan(0);
  const folder = join(homedir(), 'audit', 'CAB-1977', evidenceRun, test.info().testId);
  await mkdir(folder, { recursive: true, mode: 0o700 });
  await writeFile(join(folder, 'trace-console-' + name + '.png'), screenshot, { mode: 0o600 });
}

test.beforeEach(async ({ page }) => {
  // The shared fixture checks its credential at import time. Keep --list offline.
  const { loginAndGetToken } = await import('../fixtures/audit-auth');
  await loginAndGetToken(page);
});

test('CAB-1988: correlate a live call with its Tempo span and detail waterfall', async ({
  page,
  request,
}) => {
  const traceId = process.env.STOA_AUDIT_TRACE_ID || '';
  expect(/^(?!0{32}$)[a-f0-9]{32}$/.test(traceId), 'Provide a recent traffic phase trace ID').toBe(
    true
  );
  const calls = await openCalls(page);
  expect(calls.total).toBeGreaterThan(0);
  expect(Array.isArray(calls.transactions)).toBe(true);
  const row: TraceRow | undefined = calls.transactions.find(
    (t: TraceRow) => t.trace_id === traceId
  );
  if (!row?.id) throw new Error('Audit trace missing from the 50 most recent transactions');

  const total = page.locator('[aria-label="Total Requests (1h)"]').locator('p').nth(1);
  await expect(total).toHaveText(/^[1-9]\d*(?:\.\dK)?$/);
  // OpenSearch lists a span ID as the row key. The detail resolves the full trace.
  await page.getByRole('searchbox', { name: 'Search by trace ID or route' }).fill(row.id);
  const action = page.getByRole('button', { name: /^View trace / });
  await expect(action).toHaveCount(1);
  await capture(page, 'live-calls');

  const key = encodeURIComponent(row.id);
  const [detailResponse] = await Promise.all([
    page.waitForResponse(
      (r) =>
        r.request().method() === 'GET' && new URL(r.url()).pathname === transactions + '/' + key
    ),
    action.click(),
  ]);
  const detail = await liveResponse(detailResponse);
  await expect(page).toHaveURL(dashboard + '/trace/' + key);
  expect(detail.trace_id === traceId).toBe(true);
  expect(Array.isArray(detail.spans)).toBe(true);
  await expect(page.getByText('trace_id', { exact: true }).locator('..')).toContainText(traceId);

  const result = await request.get(new URL('/api/traces/' + traceId, tempo).href, {
    headers: { Accept: 'application/json' },
    maxRedirects: 0,
  });
  expect(result.status()).toBe(200);
  const { batches }: { batches: TempoBatch[] } = await result.json();
  expect(Array.isArray(batches)).toBe(true);
  const tempoNames = new Set(
    batches
      .flatMap((batch) => batch.scopeSpans ?? batch.instrumentationLibrarySpans ?? [])
      .flatMap((scope) => scope.spans ?? [])
      .filter(
        (span) =>
          span.traceId &&
          (span.traceId.toLowerCase() === traceId ||
            Buffer.from(span.traceId, 'base64').toString('hex') === traceId)
      )
      .map((span) =>
        detail.source === 'opensearch' ? (requestNames[span.name] ?? span.name) : span.name
      )
  );
  const span = detail.spans.find(
    (s: { name: string; service: string }) =>
      s.name?.trim() && s.name !== 'unknown' && s.service?.trim() && tempoNames.has(s.name)
  );
  if (!span) throw new Error('No named detail span matched the audit trace in Tempo');
  const waterfall = page.getByRole('heading', { name: 'Trace Waterfall' }).locator('..');
  const prefix = span.name + ' (' + span.service + ') — ';
  await expect(waterfall).toBeVisible();
  const escaped = prefix.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const bar = waterfall.getByTitle(new RegExp('^' + escaped + '\\d+(?:\\.\\d+)?(?:µs|ms)$'));
  await expect(bar.first()).toBeVisible();
  await capture(page, 'trace-waterfall');
});

test('CAB-1988: an empty route filter shows no synthetic rows', async ({ page }) => {
  const calls = await openCalls(page, '/audit-missing-' + randomUUID());
  // Tempo search ignores route filters. A missing backend is not an empty result.
  expect(calls.source).toBe('opensearch');
  expect(calls.total).toBe(0);
  expect(calls.transactions).toEqual([]);
  await expect(page.getByText(/^No trace spans found for this filter/)).toBeVisible();
  await expect(page.getByRole('button', { name: /^View trace / })).toHaveCount(0);
  await capture(page, 'empty-calls');
});

test('CAB-1988: eBPF panel or explicit disabled state (CAB-1986)', async ({ page }) => {
  await openCalls(page);
  const panel = page.getByRole('heading', { name: /\beBPF\b/i });
  const disabled = page.getByText(/^eBPF disabled$/i);
  await expect(panel.or(disabled).first(), 'CAB-1986: missing eBPF evidence').toBeVisible();
  await capture(page, 'ebpf');
});
