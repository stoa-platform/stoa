// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderWithProviders } from '../../../test/helpers';
import { LiveTraces, type TraceEntry } from './LiveTraces';

const trace: TraceEntry = {
  id: 'one',
  route: '/v1/orders',
  method: 'GET',
  mode: 'envoy',
  statusCode: 200,
  durationMs: 0,
  timestamp: '2026-12-22T10:00:00Z',
  spans: [],
};
const header = 'id,timestamp,method,route,mode,statusCode,durationMs';
const createObjectURL = vi.fn((_blob: Blob) => 'blob:traces');
const revokeObjectURL = vi.fn();
const download = () => screen.getByRole('button', { name: 'Exporter CSV' });

describe('regression/CAB-3301 LiveTraces CSV', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.stubGlobal('URL', Object.assign(class extends URL {}, { createObjectURL, revokeObjectURL }));
    vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {});
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
  });

  it('downloads the filtered rows in input order across all three pages', async () => {
    const user = userEvent.setup();
    const ids = ['z', 'a', 'c', 'd', 'b'];
    const traces = [
      { ...trace, id: 'other', route: '/users' },
      { ...trace, id: 'gateway', mode: 'edge-mcp' },
      ...ids.map((id) => ({ ...trace, id })),
    ];
    renderWithProviders(<LiveTraces traces={traces} pageSize={2} />);
    await user.type(screen.getByRole('searchbox'), 'ORDERS');
    await user.selectOptions(screen.getByRole('combobox'), 'edge-mcp');
    await user.click(download());
    expect(await createObjectURL.mock.calls[0][0].text()).toBe(
      header + '\r\ngateway,2026-12-22T10:00:00Z,GET,/v1/orders,edge-mcp,200,0'
    );
    await user.click(screen.getByRole('button', { name: 'Envoy uniquement' }));
    await user.click(screen.getByRole('button', { name: 'Next page' }));
    expect(screen.getByText('3–4 of 5')).toBeVisible();
    await user.click(download());

    const blob = createObjectURL.mock.calls[1][0];
    expect(blob).toBeInstanceOf(Blob);
    expect(blob.type).toBe('text/csv;charset=utf-8');
    const rows = ids.map((id) => `${id},2026-12-22T10:00:00Z,GET,/v1/orders,envoy,200,0`);
    expect(await blob.text()).toBe([header, ...rows].join('\r\n'));
    const link = vi.mocked(HTMLAnchorElement.prototype.click).mock.contexts[1];
    expect(link.download).toBe('live-traces.csv');
    expect(link.href).toBe('blob:traces');
    expect(link.isConnected).toBe(false);
    expect(revokeObjectURL).toHaveBeenCalledWith('blob:traces');
    expect(revokeObjectURL).toHaveBeenCalledTimes(2);
  });

  it('quotes CSV metacharacters and preserves UTF-8 and zero values', async () => {
    const row = { ...trace, id: 'a,b', route: '/été/"x"\r\ny', method: 'G\nET', mode: 'a\rb' };
    renderWithProviders(<LiveTraces traces={[row]} />);
    fireEvent.click(download());
    expect(await createObjectURL.mock.calls[0][0].text()).toBe(
      header + '\r\n"a,b",2026-12-22T10:00:00Z,"G\nET","/été/""x""\r\ny","a\rb",200,0'
    );
  });

  it('neutralizes spreadsheet formulas before quoting without changing normal cells', async () => {
    const ids = ['=1', '+2', '-3', '@a', '\tx', '\rx', '  =1+1', '\u0001+cmd', 'ok'];
    const traces = ids.map((id) => ({ ...trace, id }));
    renderWithProviders(<LiveTraces traces={traces} />);
    fireEvent.click(download());
    const values = ["'=1", "'+2", "'-3", "'@a", "'\tx", '"\'\rx"', "'  =1+1", "'\u0001+cmd", 'ok'];
    const rows = values.map((id) => id + ',2026-12-22T10:00:00Z,GET,/v1/orders,envoy,200,0');
    expect(await createObjectURL.mock.calls[0][0].text()).toBe([header, ...rows].join('\r\n'));
  });

  it('removes the link and revokes its URL on click failure', ({ onTestFinished }) => {
    const onError = (event: ErrorEvent) => {
      if (event.error.message === 'Download failed') event.preventDefault();
    };
    window.addEventListener('error', onError);
    onTestFinished(() => window.removeEventListener('error', onError));
    vi.mocked(HTMLAnchorElement.prototype.click).mockImplementationOnce(function () {
      expect(this.isConnected).toBe(true);
      throw new Error('Download failed');
    });
    renderWithProviders(<LiveTraces traces={[trace]} />);
    fireEvent.click(download());
    expect(document.querySelector('a[download]')).toBeNull();
    expect(revokeObjectURL).toHaveBeenCalledExactlyOnceWith('blob:traces');
  });
});
