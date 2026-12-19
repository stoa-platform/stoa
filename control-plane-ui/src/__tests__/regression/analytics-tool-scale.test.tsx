import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, beforeAll, expect, it, vi } from 'vitest';
import * as context from '../../contexts/AuthContext';
import { AnalyticsDashboard } from '../../pages/AnalyticsDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

beforeAll(() => server.listen());
afterAll(() => {
  server.close();
  vi.restoreAllMocks();
});

it('keeps traffic bars proportional to calls when sorting by errors or latency', async () => {
  vi.spyOn(context, 'useAuth').mockReturnValue(createAuthMock('viewer'));
  server.use(
    http.get('*/v1/business/top-apis', () => HttpResponse.json([])),
    http.get('*/v1/tenants/:tenant/executions/taxonomy', () => HttpResponse.json({ items: [] })),
    http.get('*/v1/metrics/query_range', () => HttpResponse.json({ data: { result: [] } })),
    http.get('*/v1/metrics/query', ({ request }) => {
      const query = new URL(request.url).searchParams.get('query') || '';
      const values = query.includes('status="error"')
        ? [2, 3, 1]
        : query.includes('duration_seconds')
          ? [0.2, 0.1, 0.5]
          : [100, 10, 50];
      const result = ['busy', 'flaky', 'slow'].map((tool, i) => ({
        metric: { tool },
        value: [1, String(values[i])],
      }));
      return HttpResponse.json({ data: { result: query.includes('by (tool)') ? result : [] } });
    })
  );
  renderWithProviders(<AnalyticsDashboard />);
  await screen.findByText('3 err');
  await screen.findByText('500ms');

  const widths = () =>
    screen
      .getAllByRole('button', { name: /^Tool / })
      .map((row) => row.querySelector<HTMLElement>('[style*="width"]')?.style.width);
  expect(widths()).toEqual(['100%', '50%', '10%']);
  fireEvent.click(screen.getByRole('button', { name: 'Sort by errors' }));
  expect(widths()).toEqual(['10%', '100%', '50%']);
  fireEvent.click(screen.getByRole('button', { name: 'Sort by latency' }));
  expect(widths()).toEqual(['50%', '100%', '10%']);
});
