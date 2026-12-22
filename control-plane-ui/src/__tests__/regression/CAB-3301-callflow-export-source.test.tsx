// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, within } from '@testing-library/react';
import { useNavigate, useRoutes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { LiveTraces } from '../../pages/CallFlow/components/LiveTraces';
import { TraceDetail } from '../../pages/CallFlow/TraceDetail';
import { renderWithProviders } from '../../test/helpers';

const getDetail = vi.hoisted(() => vi.fn());
vi.mock('../../services/api', () => ({ apiService: { getTransactionDetail: getDetail } }));

function CallFlow() {
  const navigate = useNavigate();
  const common = { method: 'GET', statusCode: 200, durationMs: 5, spans: [] };
  const base = { ...common, timestamp: '2026-12-22T10:00:00Z' };
  const traces = [
    { ...base, id: 'g1', mode: 'edge-mcp', route: '/users' },
    { ...base, id: 'e1', mode: 'envoy', route: '/orders' },
  ];
  const list = <LiveTraces traces={traces} onSelectTrace={(id) => navigate('/' + id)} />;
  return useRoutes([
    { path: '/', element: list },
    { path: '/:traceId', element: <TraceDetail /> },
  ]);
}

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it('CAB-3301 exports only the selected Envoy traffic and shows its Gateway on drill-down', async () => {
  const createObjectURL = vi.fn((_blob: Blob) => 'blob:traces');
  const revokeObjectURL = vi.fn();
  vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL, revokeObjectURL }));
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  const detail = { trace_id: 'e1', status_code: 200, total_duration_ms: 5, spans: [] };
  getDetail.mockResolvedValueOnce({ ...detail, response_headers: { 'x-stoa-mode': 'envoy' } });
  renderWithProviders(<CallFlow />);
  fireEvent.click(screen.getByRole('button', { name: 'Envoy uniquement' }));
  fireEvent.click(screen.getByRole('button', { name: 'Exporter CSV' }));
  expect(await createObjectURL.mock.calls[0][0].text()).toBe(
    'id,timestamp,method,route,mode,statusCode,durationMs\r\ne1,2026-12-22T10:00:00Z,GET,/orders,envoy,200,5'
  );
  fireEvent.click(screen.getByText('GET /orders'));
  const card = within(await screen.findByLabelText('Gateway'));
  expect(getDetail).toHaveBeenCalledExactlyOnceWith('e1');
  expect(card.getByText('Envoy')).toBeVisible();
  expect(card.getByText('envoy mode')).toBeVisible();
});
