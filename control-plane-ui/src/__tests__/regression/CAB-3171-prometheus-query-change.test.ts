// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, renderHook, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { usePrometheusQuery, usePrometheusRange } from '../../hooks/usePrometheus';
import { httpClient } from '../../services/http';

vi.mock('../../services/http', async () => {
  const actual = await vi.importActual<typeof import('../../services/http')>('../../services/http');
  return { ...actual, httpClient: { get: vi.fn() } };
});

const get = httpClient.get as ReturnType<typeof vi.fn>;

function response(value: string) {
  const result = [{ metric: {}, value: [1000, value] }];
  return { data: { status: 'success', data: { resultType: 'vector', result } } };
}

describe('regression/CAB-3171', () => {
  beforeEach(() => {
    get.mockReset();
  });

  it('clears stale results when the Prometheus query changes', async () => {
    let resolveOld!: (value: ReturnType<typeof response>) => void;
    const pending = new Promise((resolve) => {
      resolveOld = resolve;
    });
    const first = response('1');
    const latest = response('3');
    get.mockRejectedValueOnce(new Error('unavailable'));
    get.mockResolvedValueOnce(first).mockReturnValueOnce(pending).mockResolvedValueOnce(latest);

    const { result, rerender } = renderHook((query) => usePrometheusQuery(query, 0), {
      initialProps: '',
    });
    expect(get).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ data: null, error: null, loading: false });

    rerender('rate(requests_total[5m])');
    await waitFor(() => expect(result.current.error).toBe('unavailable'));

    rerender('up');
    expect(result.current).toMatchObject({ data: null, error: null, loading: true });
    await waitFor(() => expect(result.current.data).toEqual(first.data.data.result));

    rerender('sum(up)');
    expect(result.current).toMatchObject({ data: null, error: null, loading: true });

    rerender('count(up)');
    await waitFor(() => expect(result.current.data).toEqual(latest.data.data.result));
    await act(async () => resolveOld(response('2')));
    expect(result.current).toMatchObject({
      data: latest.data.data.result,
      error: null,
      loading: false,
    });

    get.mockClear();
    rerender('');
    expect(get).not.toHaveBeenCalled();
    expect(result.current).toMatchObject({ data: null, error: null, loading: false });
  });

  it('clears range data, series and errors across query changes', async () => {
    get.mockResolvedValueOnce({
      data: { data: { result: [{ metric: {}, values: [[1000, '1']] }] } },
    });
    get.mockRejectedValueOnce(new Error('unavailable'));

    const { result, rerender } = renderHook((query) => usePrometheusRange(query, 60, '15s', 0), {
      initialProps: 'up',
    });
    await waitFor(() => expect(result.current.series).toHaveLength(1));

    rerender('sum(up)');
    expect(result.current).toMatchObject({ data: null, series: null, error: null, loading: true });
    await waitFor(() => expect(result.current.error).toBe('unavailable'));

    rerender('');
    expect(result.current).toMatchObject({ data: null, series: null, error: null, loading: false });
    expect(get).toHaveBeenCalledTimes(2);
  });
});
