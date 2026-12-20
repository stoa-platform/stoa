// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0
import { act, renderHook, waitFor } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { usePrometheusQuery, usePrometheusRange } from '../../hooks/usePrometheus';

const get = vi.hoisted(() => vi.fn());
vi.mock('../../services/http', () => ({ httpClient: { get } }));

it('keeps the latest instant and range results when an older query finishes last', async () => {
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  get.mockImplementation(async (url, { params: { query } }) => {
    if (query === 'old') await pending;
    const point = [1, query === 'new' ? '2' : '1'];
    const sample = url.endsWith('/query') ? { value: point } : { values: [point] };
    return { data: { data: { result: [{ metric: { query }, ...sample }] } } };
  });
  function useResults(query: string) {
    const { data } = usePrometheusQuery(query, 0);
    const { data: points, series } = usePrometheusRange(query, 60, '15s', 0);
    return [data?.[0].metric.query, points?.[0].value, series?.[0].metric.query];
  }
  const { result, rerender } = renderHook(useResults, { initialProps: 'old' });
  rerender('new');
  await waitFor(() => expect(result.current).toEqual(['new', 2, 'new']));
  await act(async () => release());
  expect(result.current).toEqual(['new', 2, 'new']);
});
