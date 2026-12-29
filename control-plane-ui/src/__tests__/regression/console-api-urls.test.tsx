import { ToastProvider } from '@stoa/shared/components/Toast';
import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { useAuth } from '../../contexts/AuthContext';
import { SkillsList } from '../../pages/Skills/SkillsList';
import { Webhooks } from '../../pages/Webhooks';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
beforeEach(() => vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin')));
afterEach(() => {
  server.resetHandlers();
  vi.unstubAllGlobals();
  vi.resetModules();
});
afterAll(() => server.close());

// The API serves webhooks without /v1, and the page used to load the first letter typed
it('loads the webhooks of the tenant that a platform admin submits', async () => {
  const auth = createAuthMock('cpi-admin');
  vi.mocked(useAuth).mockReturnValue({ ...auth, user: { ...auth.user!, tenant_id: undefined } });
  const tenants: unknown[] = [];
  server.use(
    http.get(`${config.api.baseUrl}/tenants/:tenant/webhooks`, ({ params }) => {
      tenants.push(params.tenant);
      return HttpResponse.json({ items: [], total: 0 });
    })
  );
  renderWithProviders(
    <ToastProvider>
      <Webhooks />
    </ToastProvider>
  );
  const field = screen.getByRole('textbox', { name: /Enter tenant ID/ });
  fireEvent.change(field, { target: { value: 'a' } });
  fireEvent.change(field, { target: { value: 'acme' } });
  fireEvent.click(screen.getByRole('button', { name: 'Load Webhooks' }));
  expect(await screen.findByRole('heading', { name: /Webhook Notifications/ })).toBeVisible();
  await vi.waitFor(() => expect(tenants).toEqual(['acme']));
});

it('does not present a failed skills request as an empty list', async () => {
  server.use(
    http.get(`${config.api.baseUrl}/v1/gateway/admin/skills`, () =>
      HttpResponse.json({ detail: 'Not Found' }, { status: 404 })
    )
  );
  renderWithProviders(
    <ToastProvider>
      <SkillsList />
    </ToastProvider>
  );
  expect(await screen.findByRole('alert')).toBeVisible();
  expect(screen.queryByText('No skills configured')).not.toBeInTheDocument();
});

it('sends requests and embeds to the hosts set at runtime', async () => {
  vi.resetModules();
  vi.stubGlobal('__STOA_RUNTIME__', {
    VITE_API_URL: 'https://console.example.com/api',
    VITE_BASE_DOMAIN: 'example.com',
  });
  const { httpClient } = await import('../../services/http');
  const { isAllowedEmbedUrl } = await import('../../utils/navigation');
  let requested = '';
  server.use(
    http.get('https://console.example.com/api/v1/tenants', ({ request }) => {
      requested = request.url;
      return HttpResponse.json([]);
    })
  );
  await httpClient.get('/v1/tenants');
  expect(requested).toBe('https://console.example.com/api/v1/tenants');
  expect(isAllowedEmbedUrl('https://grafana.example.com/d/abc')).toBe(true);
  expect(isAllowedEmbedUrl('https://grafana.gostoa.dev/d/abc')).toBe(false);
});
