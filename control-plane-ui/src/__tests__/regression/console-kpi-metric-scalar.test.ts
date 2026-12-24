import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { config } from '../../config';
import { server } from '../../test/mocks/server';
import { platformClient } from '../../services/api/platform';

const url = `${config.api.baseUrl}/v1/metrics/query`;

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe('regression/console-kpi-metric-scalar', () => {
  it.each([
    ['a value', [{ metric: {}, value: [1, '0.87'] }], 0.87],
    ['a real zero', [{ metric: {}, value: [1, '0'] }], 0],
    ['an empty result', [], null],
    ['NaN', [{ metric: {}, value: [1, 'NaN'] }], null],
    ['+Inf', [{ metric: {}, value: [1, '+Inf'] }], null],
  ])('reads %s', async (_case, result, expected) => {
    server.use(http.get(url, () => HttpResponse.json({ status: 'success', data: { result } })));
    await expect(platformClient.getMetricScalar('up')).resolves.toBe(expected);
  });

  it('rejects when the proxy fails', async () => {
    server.use(http.get(url, () => HttpResponse.json({}, { status: 503 })));
    await expect(platformClient.getMetricScalar('up')).rejects.toThrow();
  });
});
