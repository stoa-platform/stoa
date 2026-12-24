import { cleanup, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';
import type { ReactNode } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import App from './App';
import { ADVANCED_SCREENS, isScreenEnabled } from './advancedScreens';
import { config } from './config';
import { createAuthMock } from './test/helpers';
import { server } from './test/mocks/server';

vi.mock('./contexts/AuthContext', () => ({
  AuthProvider: ({ children }: { children: ReactNode }) => children,
  useAuth: () => createAuthMock('cpi-admin'),
}));
// EnvironmentProvider reads the OIDC session directly.
vi.mock('react-oidc-context', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('./components/Layout', () => ({
  Layout: ({ children }: { children: ReactNode }) => <main>{children}</main>,
}));

const publicScreens = [
  ...['/', '/apis', '/contracts', '/subscriptions', '/consumers', '/applications', '/ai-tools'],
  ...['/mcp-servers', '/api-deployments', '/promotions', '/gateways', '/observability'],
  ...['/audit-log', '/tenants', '/webhooks', '/credential-mappings', '/skills'],
  ...['/tool-permissions', '/gateway', '/drift', '/observability/live-calls'],
  ...['/ai-tools/subscriptions', '/ai-tools/usage', '/gateways/gw-1', '/apis/t1/a1'],
];
const detailScreens = ['/federation/accounts/acc-1', '/HEGEMON', '/gateways/modes/', '/%6cogs'];

beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
afterEach(() => {
  cleanup();
  config.features.enableAdvancedScreens = false;
});
afterAll(() => server.close());

/** The guard decides on the first render, before the lazy page loads. */
function isRefused(route: string): boolean {
  server.use(http.get('*', () => HttpResponse.json({}, { status: 503 })));
  render(
    <QueryClientProvider
      client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}
    >
      <MemoryRouter initialEntries={[route]}>
        <App />
      </MemoryRouter>
    </QueryClientProvider>
  );
  expect(screen.getByRole('main')).toBeInTheDocument();
  return screen.queryByTestId('screen-not-available') !== null;
}

describe('advanced screens', () => {
  it('lists 31 distinct screens', () => {
    expect(new Set(ADVANCED_SCREENS).size).toBe(31);
    expect(ADVANCED_SCREENS.filter((route) => publicScreens.includes(route))).toEqual([]);
  });

  it.each([...ADVANCED_SCREENS, ...detailScreens])('refuses %s when the flag is off', (route) => {
    expect(isRefused(route)).toBe(true);
    expect(screen.getByRole('heading', { name: 'Screen not available' })).toBeVisible();
    expect(screen.getByRole('link', { name: 'Back to the dashboard' })).toHaveAttribute(
      'href',
      '/'
    );
  });

  it.each([...ADVANCED_SCREENS, ...detailScreens])('opens %s when the flag is on', (route) => {
    config.features.enableAdvancedScreens = true;
    expect(isRefused(route)).toBe(false);
  });

  it.each(publicScreens)('opens %s when the flag is off', (route) => {
    expect(isRefused(route)).toBe(false);
  });

  it('shows the same page for an unknown address', () => {
    expect(isRefused('/does-not-exist')).toBe(true);
  });

  it('tells whether a link target is enabled, query string included', () => {
    expect(isScreenEnabled('/logs?service=gateway')).toBe(false);
    expect(isScreenEnabled('/apis?tab=backends')).toBe(true);
    config.features.enableAdvancedScreens = true;
    expect(isScreenEnabled('/logs?service=gateway')).toBe(true);
  });
});
