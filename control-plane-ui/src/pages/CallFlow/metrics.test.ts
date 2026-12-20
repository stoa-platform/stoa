import { describe, expect, it } from 'vitest';
import { buildLiveCallsQueries, isRenderableRouteLabel, MODE_FILTER, ROUTE_LABEL } from './metrics';

describe('isRenderableRouteLabel', () => {
  it.each(['', ' ', '   ', '\t\n'])(
    'returns false for empty or whitespace-only label %j',
    (label) => {
      expect(isRenderableRouteLabel(label)).toBe(false);
    }
  );

  it.each([
    'unknown',
    'UNKNOWN',
    'Unknown',
    ' unknown ',
    '(unlabelled)',
    '(UNLABELLED)',
    ' (Unlabelled) ',
  ])(
    'returns false for placeholder label %j regardless of case or surrounding whitespace',
    (label) => {
      expect(isRenderableRouteLabel(label)).toBe(false);
    }
  );

  it('returns true for a real route path', () => {
    expect(isRenderableRouteLabel('/mcp')).toBe(true);
  });
});

describe('buildLiveCallsQueries', () => {
  const queries = buildLiveCallsQueries('6h');
  const routeLabelFilter = `${ROUTE_LABEL}!=""`;

  it('interpolates the selected time range into totalRequests and applies MODE_FILTER', () => {
    expect(queries.totalRequests).toContain('[6h]');
    expect(queries.totalRequests).toContain(MODE_FILTER);
  });

  it('keeps the fixed [5m] rate window for p50Latency', () => {
    expect(queries.p50Latency).toContain('[5m]');
    expect(queries.p50Latency).not.toContain('[6h]');
    expect(queries.p50Latency).toContain(MODE_FILTER);
  });

  it('keeps the fixed [1h] window for trafficHeatmap', () => {
    expect(queries.trafficHeatmap).toContain('[1h]');
    expect(queries.trafficHeatmap).not.toContain('[6h]');
    expect(queries.trafficHeatmap).toContain(routeLabelFilter);
  });

  it('interpolates the time range and the http_route filter into topRoutesCalls', () => {
    expect(queries.topRoutesCalls).toContain('[6h]');
    expect(queries.topRoutesCalls).toContain(routeLabelFilter);
    expect(queries.topRoutesCalls).toContain(`${ROUTE_LABEL}!="unknown"`);
    expect(queries.topRoutesCalls).toContain(`${ROUTE_LABEL}!="(unlabelled)"`);
    expect(queries.topRoutesCalls).toContain(MODE_FILTER);
  });
});
