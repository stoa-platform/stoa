import { screen } from '@testing-library/react';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import * as auth from '@/contexts/AuthContext';
import { EnvironmentProvider } from '@/contexts/EnvironmentContext';
import { Certificates } from '@/pages/Certificates';
import { createAuthMock, mockTenant, renderWithProviders } from '@/test/helpers';

vi.mock('react-oidc-context', () => ({ useAuth: () => ({ user: null }) }));
const cert = {
  id: 'cert-1',
  subject_dn: 'CN=example',
  status: 'active',
  fingerprint_sha256: 'abcdef',
  created_at: '2025-01-01T00:00:00Z',
  not_after: '2026-01-01T00:00:00Z',
};
const server = setupServer(
  http.get('*/v1/tenants', () => HttpResponse.json([mockTenant()])),
  http.get('*/v1/consumers/:tenant', () => HttpResponse.json({ items: [] })),
  http.get('*/ca/certificates', () => HttpResponse.json({ items: [cert], total: 1 }))
);

describe('regression/certificates-subday', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  afterEach(() => vi.restoreAllMocks());
  it.each([
    [12 * 60 * 60 * 1000, '1d remaining'],
    [0, 'Expired'],
    [-1000, 'Expired'],
  ])('with %i ms remaining shows %s', async (remainingMs, label) => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse(cert.not_after) - remainingMs);
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('viewer'));
    renderWithProviders(
      <EnvironmentProvider>
        <ToastProvider>
          <Certificates />
        </ToastProvider>
      </EnvironmentProvider>
    );
    expect(await screen.findByText(label, { selector: 'p' })).toBeInTheDocument();
  });
});
