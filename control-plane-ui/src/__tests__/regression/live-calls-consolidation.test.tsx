/**
 * Regression: legacy call-flow URLs must land in Live Calls.
 */
import { describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { createPath, useLocation } from 'react-router-dom';
import App from '../../App';
import { renderWithProviders } from '../../test/helpers';

// Load the route modules before timing the redirect assertions.
import '../../pages/CallFlow';
import '../../pages/CallFlow/LegacyCallFlowTraceRedirect';

vi.mock('react-oidc-context', () => {
  const oidc = { isAuthenticated: true, isLoading: false, user: null };
  return { useAuth: () => oidc, hasAuthParams: () => false };
});

vi.mock('../../components/Layout', () => ({
  Layout: ({ children }: { children: ReactNode }) => children,
}));

vi.mock('../../pages/CallFlow', () => ({
  CallFlowDashboard: LocationProbe,
  TraceDetail: LocationProbe,
}));

function LocationProbe() {
  return <output data-testid="location">{createPath(useLocation())}</output>;
}

describe('regression/live-calls-consolidation', () => {
  it.each([
    ['/call-flow/trace/abc123', '/observability/live-calls/trace/abc123'],
    ['/call-flow/trace/abc%2F123%3Fx%3D1', '/observability/live-calls/trace/abc%2F123%3Fx%3D1'],
    ['/call-flow', '/observability/live-calls'],
  ])('redirects %s to %s', async (route, destination) => {
    renderWithProviders(<App />, { route });

    const location = await screen.findByTestId('location', undefined, { timeout: 3000 });
    expect(location.textContent).toBe(destination);
  });
});
