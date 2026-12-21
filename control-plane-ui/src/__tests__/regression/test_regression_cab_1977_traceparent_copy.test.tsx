// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { Route, Routes } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { TraceDetail } from '../../pages/CallFlow/TraceDetail';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const traceId = '4BF92F3577B34DA6A3CE929D0E0E4736';
const originalClipboard = navigator.clipboard;
const writeText = vi.fn<(text: string) => Promise<void>>();

async function renderTrace(id = traceId, metadata: Record<string, string> = {}) {
  server.use(
    http.get(`${config.api.baseUrl}/v1/monitoring/transactions/tx-1`, () =>
      HttpResponse.json({
        trace_id: id,
        method: 'GET',
        path: '/test',
        status_code: 200,
        started_at: '2026-01-01T00:00:00Z',
        total_duration_ms: 5,
        spans: [
          {
            name: 'gateway_ingress',
            service: 'gateway',
            start_offset_ms: 0,
            duration_ms: 5,
            status: 'success',
            metadata,
          },
        ],
      })
    )
  );
  renderWithProviders(
    <Routes>
      <Route path="/trace/:traceId" element={<TraceDetail />} />
    </Routes>,
    { route: '/trace/tx-1' }
  );
  await screen.findByText('Trace Context');
}

const copyId = () => screen.getByRole('button', { name: 'Copier trace_id' });
const copyParent = () => screen.getByRole('button', { name: 'Copier traceparent' });

describe('regression/CAB-1977 trace context copy (CAB-3283)', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    Object.assign(navigator, { clipboard: { writeText } });
  });
  afterEach(() => {
    Object.assign(navigator, { clipboard: originalClipboard });
    server.resetHandlers();
  });
  afterAll(() => server.close());

  it('AC4: copies the exact trace ID returned by the API', async () => {
    await renderTrace();
    fireEvent.click(copyId());
    expect(writeText).toHaveBeenCalledWith(traceId);
    expect(await screen.findByRole('status')).toHaveTextContent('trace_id');
  });

  it.each(['legacy-ID ', '0'.repeat(32), '-', ''])(
    'AC5: only offers raw copy for "%s"',
    async (id) => {
      await renderTrace(id);
      expect(screen.queryByRole('button', { name: 'Copier traceparent' })).toBeNull();
      fireEvent.click(copyId());
      await screen.findByRole('status');
      expect(writeText).toHaveBeenCalledWith(id);
    }
  );

  it.each(['span_id', 'span.id', 'spanId'])('AC6: copies the parent using %s', async (key) => {
    await renderTrace(traceId, { [key]: '00F067AA0BA902B7' });
    fireEvent.click(copyParent());
    await screen.findByRole('status');
    expect(writeText).toHaveBeenCalledWith(
      '00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01'
    );
  });

  it('AC7: copies a generated parent if no span ID is available', async () => {
    await renderTrace();
    fireEvent.click(copyParent());
    await screen.findByRole('status');
    expect(writeText).toHaveBeenCalledWith(
      expect.stringMatching(/^00-4bf92f3577b34da6a3ce929d0e0e4736-(?!0{16})[a-f0-9]{16}-01$/)
    );
  });

  it('AC8: confirms only after the clipboard write resolves', async () => {
    let finish!: () => void;
    writeText.mockReturnValueOnce(
      new Promise<void>((resolve) => {
        finish = resolve;
      })
    );
    await renderTrace();
    fireEvent.click(copyParent());
    expect(writeText).toHaveBeenCalledOnce();
    expect(screen.queryByRole('status')).toBeNull();
    finish();
    expect(await screen.findByRole('status')).toHaveTextContent('traceparent');
  });

  it.each([undefined, {}])(
    'AC9: reports unavailable clipboard %j and allows retry',
    async (clipboard) => {
      Object.assign(navigator, { clipboard });
      await renderTrace();
      fireEvent.click(copyId());
      expect(await screen.findByRole('alert')).toHaveTextContent(/.+/);
      expect(screen.queryByRole('status')).toBeNull();
      Object.assign(navigator, { clipboard: { writeText } });
      fireEvent.click(copyId());
      await screen.findByRole('status');
      expect(writeText).toHaveBeenCalledWith(traceId);
      expect(screen.queryByRole('alert')).toBeNull();
    }
  );

  it('AC10: reports rejection and retries without a false confirmation', async () => {
    writeText.mockRejectedValueOnce(new Error('Denied'));
    await renderTrace();
    fireEvent.click(copyParent());
    await screen.findByRole('alert');
    expect(screen.queryByRole('status')).toBeNull();
    fireEvent.click(copyParent());
    await screen.findByRole('status');
    expect(screen.queryByRole('alert')).toBeNull();
    expect(writeText).toHaveBeenCalledTimes(2);
    expect(writeText.mock.calls[1]).toEqual(writeText.mock.calls[0]);
  });
});
