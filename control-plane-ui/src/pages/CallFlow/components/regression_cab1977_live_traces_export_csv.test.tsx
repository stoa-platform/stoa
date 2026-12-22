// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { LiveTraces, type TraceEntry } from './LiveTraces';

const trace: TraceEntry = {
  id: 'first',
  timestamp: '2026-03-17T12:00:00Z',
  method: 'GET',
  route: '/orders',
  mode: 'envoy',
  statusCode: 200,
  durationMs: 42,
  spans: [],
};
const header = 'id,timestamp,method,route,mode,statusCode,durationMs';

async function downloadCsv() {
  const createObjectURL = vi.fn((_blob: Blob) => 'blob:traces');
  const revokeObjectURL = vi.fn();
  vi.stubGlobal('URL', { createObjectURL, revokeObjectURL });
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});

  const button = screen.getByRole('button', { name: 'Exporter CSV' });
  expect(button).toHaveAttribute('data-testid', 'live-traces-export-csv');
  fireEvent.click(button);

  expect(click).toHaveBeenCalledOnce();
  expect(click.mock.contexts[0]).toMatchObject({
    href: 'blob:traces',
    download: 'live-traces.csv',
  });
  expect(revokeObjectURL).toHaveBeenCalledWith('blob:traces');
  const blob = createObjectURL.mock.calls[0][0];
  expect(blob.type).toMatch(/^text\/csv/);
  return blob.text();
}

describe('regression/CAB-1977 LiveTraces CSV export', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('exports only matching Envoy traces across all pages, by route or ID', async () => {
    const traces = [
      trace,
      { ...trace, id: 'gateway', mode: 'edge-mcp' },
      { ...trace, id: 'unrelated', route: '/billing' },
      { ...trace, id: 'orders-2', route: '/items', statusCode: 503, durationMs: 0 },
    ];
    render(<LiveTraces traces={traces} pageSize={1} />);
    fireEvent.change(screen.getByRole('searchbox'), { target: { value: ' ORDERS ' } });
    fireEvent.click(screen.getByRole('button', { name: 'Envoy uniquement' }));
    fireEvent.click(screen.getByRole('button', { name: 'Next page' }));

    expect(await downloadCsv()).toBe(
      [
        header,
        'first,2026-03-17T12:00:00Z,GET,/orders,envoy,200,42',
        'orders-2,2026-03-17T12:00:00Z,GET,/items,envoy,503,0',
      ].join('\r\n')
    );
  });

  it('respects the selected mode and escapes commas, quotes and line breaks', async () => {
    const link = { ...trace, id: 'a,b', mode: 'sidecar', route: '/café/"x"\r\ny' };
    const traces = [
      trace,
      link,
      { ...link, id: 'c"d', route: '/line\nbreak' },
      { ...link, id: 'e\rf', route: '/items' },
    ];
    render(<LiveTraces traces={traces} />);
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'sidecar' } });

    expect(await downloadCsv()).toBe(
      [
        header,
        '"a,b",2026-03-17T12:00:00Z,GET,"/café/""x""\r\ny",sidecar,200,42',
        '"c""d",2026-03-17T12:00:00Z,GET,"/line\nbreak",sidecar,200,42',
        '"e\rf",2026-03-17T12:00:00Z,GET,/items,sidecar,200,42',
      ].join('\r\n')
    );
  });

  it('disables export for empty input and empty results until a trace matches', () => {
    const { rerender } = render(<LiveTraces traces={[]} />);
    expect(screen.getByTestId('live-traces-export-csv')).toBeDisabled();

    rerender(<LiveTraces traces={[trace]} />);
    const button = screen.getByTestId('live-traces-export-csv');
    const search = screen.getByRole('searchbox');
    fireEvent.change(search, { target: { value: 'missing' } });
    expect(button).toBeDisabled();
    fireEvent.change(search, { target: { value: '' } });
    expect(button).toBeEnabled();
  });
});
