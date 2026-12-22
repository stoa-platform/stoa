// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import { Route, Routes } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import { TraceDetail } from './TraceDetail';

const getDetail = vi.hoisted(() => vi.fn());
vi.mock('../../services/api', () => ({ apiService: { getTransactionDetail: getDetail } }));

async function gateway(mode?: string, service = ' EnVoY ', source = 'tempo') {
  getDetail.mockResolvedValueOnce({
    trace_id: 'test',
    source,
    error_source: 'envoy',
    error_message: 'envoy',
    status_code: 502,
    total_duration_ms: 10,
    response_headers: mode === undefined ? {} : { ' X-StOa-MoDe ': mode },
    spans: [{ name: 'routing', service, duration_ms: 10, start_offset_ms: 0 }],
  });
  const route = <Route path="/:traceId" element={<TraceDetail />} />;
  renderWithProviders(<Routes>{route}</Routes>, { route: '/test' });
  return within(await screen.findByLabelText('Gateway'));
}

it.each([
  [' EnVoY ', 'Envoy', 'envoy mode'],
  ['edge-mcp', 'stoa-gw', 'edge-mcp mode'],
  [' SIDECAR ', 'Link', 'sidecar mode'],
  ['connect', 'Connect', 'connect mode'],
  [' MyProxy ', 'MyProxy', 'Mode de déploiement'],
])('prefers mode %s to an Envoy span', async (mode, value, subtitle) => {
  const card = await gateway(mode);
  expect(card.getByText(value)).toBeVisible();
  expect(card.getByText(subtitle)).toBeVisible();
});

const missing = [undefined, ' ', ' UNKNOWN ', 'none', 'null', 'undefined', '-', 'N/A'];
it.each(missing)('uses the exact Envoy service for %s', async (mode) => {
  expect((await gateway(mode)).getAllByText('Envoy')).toHaveLength(2);
});

it.each(['opensearch', 'tempo', 'none'])('ignores store %s and partial matches', async (source) => {
  const card = await gateway(undefined, 'my-envoy-proxy', source);
  expect(card.getByText('stoa-gw')).toBeVisible();
  expect(card.getByText('edge-mcp mode')).toBeVisible();
});
