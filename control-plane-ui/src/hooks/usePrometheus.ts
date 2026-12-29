import { useState, useEffect, useCallback, useRef } from 'react';

import { httpClient } from '../services/http';

// CAB-2029: Route through authenticated API proxy (cp-api /v1/metrics/*) instead of unauthenticated nginx pass-through.
// httpClient baseURL is https://api.gostoa.dev, so the path is /v1/... — no /api prefix.
const PROMETHEUS_BASE = '/v1/metrics';
const PROMETHEUS_TIMEOUT_MS = 10_000;
const UNLABELLED_LABEL = '(unlabelled)';

interface PrometheusResult {
  metric: Record<string, string>;
  value?: [number, string]; // instant query
  values?: [number, string][]; // range query
}

interface PrometheusResponse {
  status: string;
  data: {
    resultType: string;
    result: PrometheusResult[];
  };
}

export interface TimeSeriesPoint {
  timestamp: number;
  value: number;
}

export interface PrometheusRangeSeries {
  metric: Record<string, string>;
  values: TimeSeriesPoint[];
}

/**
 * Execute a Prometheus instant query.
 * Returns the first scalar value or null if unavailable.
 */
export function usePrometheusQuery(query: string, refreshInterval = 15_000) {
  const [previousQuery, setPreviousQuery] = useState(query);
  const [data, setData] = useState<PrometheusResult[] | null>(null);
  const [loading, setLoading] = useState(Boolean(query));
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  if (query !== previousQuery) {
    setPreviousQuery(query);
    setData(null);
    setError(null);
    setLoading(Boolean(query));
  }

  const fetchQuery = useCallback(async () => {
    const id = ++latest.current;
    if (!query) return;
    try {
      const { data: json } = await httpClient.get<PrometheusResponse>(`${PROMETHEUS_BASE}/query`, {
        params: { query },
        timeout: PROMETHEUS_TIMEOUT_MS,
      });
      if (id === latest.current) {
        setData(json.data.result);
        setError(null);
      }
    } catch (err: unknown) {
      if (id === latest.current) {
        setError(err instanceof Error ? err.message : 'Prometheus unavailable');
        setData(null);
      }
    } finally {
      if (id === latest.current) setLoading(false);
    }
  }, [query]);

  useEffect(() => {
    if (!query) return;
    fetchQuery();
    if (refreshInterval > 0) {
      const interval = setInterval(fetchQuery, refreshInterval);
      return () => {
        latest.current += 1;
        clearInterval(interval);
      };
    }
    return () => {
      latest.current += 1;
    };
  }, [fetchQuery, refreshInterval, query]);

  return { data, loading, error, refetch: fetchQuery };
}

/**
 * Execute a Prometheus range query for time-series data (sparklines).
 */
export function usePrometheusRange(
  query: string,
  durationSeconds: number,
  step: string,
  refreshInterval = 15_000
) {
  const [previousQuery, setPreviousQuery] = useState(query);
  const [data, setData] = useState<TimeSeriesPoint[] | null>(null);
  const [series, setSeries] = useState<PrometheusRangeSeries[] | null>(null);
  const [loading, setLoading] = useState(Boolean(query));
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  if (query !== previousQuery) {
    setPreviousQuery(query);
    setData(null);
    setSeries(null);
    setError(null);
    setLoading(Boolean(query));
  }

  const fetchRange = useCallback(async () => {
    const id = ++latest.current;
    if (!query) return;
    try {
      const end = Math.floor(Date.now() / 1000);
      const start = end - durationSeconds;
      const { data: json } = await httpClient.get<PrometheusResponse>(
        `${PROMETHEUS_BASE}/query_range`,
        {
          params: { query, start, end, step },
          timeout: PROMETHEUS_TIMEOUT_MS,
        }
      );
      if (id === latest.current) {
        const matrix: PrometheusRangeSeries[] = json.data.result.map((result) => ({
          metric: result.metric,
          values:
            result.values
              ?.map(([ts, val]) => ({ timestamp: ts, value: Number(val) }))
              // NaN means "no sample" (0/0), not zero
              .filter((point) => Number.isFinite(point.value)) ?? [],
        }));
        const points: TimeSeriesPoint[] =
          matrix[0]?.values?.map(({ timestamp, value }) => ({
            timestamp,
            value,
          })) ?? [];
        setSeries(matrix);
        setData(points);
        setError(null);
      }
    } catch (err: unknown) {
      if (id === latest.current) {
        setError(err instanceof Error ? err.message : 'Prometheus unavailable');
        setSeries(null);
        setData(null);
      }
    } finally {
      if (id === latest.current) setLoading(false);
    }
  }, [query, durationSeconds, step]);

  useEffect(() => {
    if (!query) return;
    fetchRange();
    if (refreshInterval > 0) {
      const interval = setInterval(fetchRange, refreshInterval);
      return () => {
        latest.current += 1;
        clearInterval(interval);
      };
    }
    return () => {
      latest.current += 1;
    };
  }, [fetchRange, refreshInterval, query]);

  return { data, series, loading, error, refetch: fetchRange };
}

/** Extract scalar value from instant query result */
export function scalarValue(results: PrometheusResult[] | null): number | null {
  if (!results || results.length === 0) return null;
  const val = results[0].value?.[1];
  if (val === undefined) return null;
  const n = parseFloat(val);
  return n === Number(val) ? n : null;
}

/** Extract results grouped by a label */
export function groupByLabel(
  results: PrometheusResult[] | null,
  label: string
): Record<string, number> {
  if (!results) return {};
  const groups = Object.create(null) as Record<string, number>;
  for (const r of results) {
    const value = r.value?.[1] || '0';
    const val = parseFloat(value);
    if (!Number.isFinite(val) || val !== Number(value)) continue;
    const raw = r.metric[label];
    const key = raw && raw.trim() ? raw : UNLABELLED_LABEL;
    groups[key] = (groups[key] ?? 0) + val;
  }
  return groups;
}
