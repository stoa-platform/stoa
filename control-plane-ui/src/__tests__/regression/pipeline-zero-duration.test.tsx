import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import Deployments from '../../pages/Deployments';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

const tracesUrl = `${config.api.baseUrl}/v1/traces`;

function renderPipelines(durations: (number | null | undefined)[], average: number) {
  const traces = durations.map((duration, index) => ({
    id: `trace-${index}`,
    trigger_type: 'push',
    trigger_source: 'git',
    status: 'success',
    created_at: '2026-01-01T12:00:00Z',
    total_duration_ms: duration,
    steps_count: 1,
    steps_completed: 1,
    steps_failed: 0,
  }));
  server.use(
    http.get(tracesUrl, () => HttpResponse.json({ traces, total: traces.length })),
    http.get(`${tracesUrl}/stats`, () =>
      HttpResponse.json({
        total: traces.length,
        by_status: { success: traces.length },
        success_rate: 100,
        avg_duration_ms: average,
      })
    )
  );
  renderWithProviders(<Deployments />);
}

describe('regression/pipeline-zero-duration', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => {
    server.resetHandlers();
    vi.restoreAllMocks();
  });
  afterAll(() => server.close());

  it('renders zero pipeline and average durations', async () => {
    renderPipelines([0], 0);
    expect(await screen.findAllByText('0ms')).toHaveLength(2);
  });

  it('formats zero duration in expanded pipeline steps', async () => {
    server.use(
      http.get(`${tracesUrl}/trace-0`, () =>
        HttpResponse.json({
          steps: [{ name: 'webhook_received', status: 'success', duration_ms: 0 }],
        })
      )
    );
    renderPipelines([0], 0);
    fireEvent.click(await screen.findByRole('button', { name: 'Pipeline trace details' }));

    const step = await screen.findByText('Webhook Received');
    expect(step.parentElement).toHaveTextContent(/^Webhook Received\s*\(0ms\)$/);
  });

  it('preserves missing and positive durations', async () => {
    renderPipelines([null, undefined, 1250], 1250);
    expect(await screen.findAllByText('-')).toHaveLength(2);
    expect(screen.getAllByText('1.25s')).toHaveLength(2);
  });
});
