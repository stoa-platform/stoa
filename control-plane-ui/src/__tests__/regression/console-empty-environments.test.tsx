import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { EnvironmentProvider, useEnvironment } from '../../contexts/EnvironmentContext';
import { server } from '../../test/mocks/server';

vi.mock('react-oidc-context', () => ({
  useAuth: () => ({ user: { access_token: 'sample' } }),
}));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function ActiveEnvironment() {
  const { activeConfig, error } = useEnvironment();
  return (
    <p>
      {activeConfig.label} / {error}
    </p>
  );
}

// An empty list left no active environment, and every screen crashed on its label
it('keeps an active environment when the API returns none', async () => {
  server.use(
    http.get(`${config.api.baseUrl}/v1/environments`, () => HttpResponse.json({ environments: [] }))
  );
  render(
    <QueryClientProvider client={new QueryClient()}>
      <EnvironmentProvider>
        <ActiveEnvironment />
      </EnvironmentProvider>
    </QueryClientProvider>
  );
  expect(await screen.findByText(/\w+ \/ No environment returned/)).toBeVisible();
});
