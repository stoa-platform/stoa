import { fireEvent, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { OnboardingWizardPage } from '../../pages/onboarding';
import { apiClient } from '../../services/api';
import { config } from '../../config';

vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'dev' }),
}));
vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ ...createAuthMock('viewer'), user: { tenant_id: 'demo-client', id: 'owner' } }),
}));
vi.mock('../../services/api', () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }));
vi.mock('../../i18n', () => ({ loadNamespace: vi.fn() }));
vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string) => key, i18n: { language: 'en' } }),
}));

const sub = {
  id: 'sub',
  application_id: 'app',
  api_id: 'demo-api-client',
  api_version: '1.0.0',
  tenant_id: 'demo-client',
  subscriber_id: 'owner',
  status: 'active',
  provisioning_status: 'ready',
};
const key = crypto.randomUUID();

describe('CAB-3279 demo onboarding', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    config.mcp.baseUrl = 'http://localhost:8081';
    config.testing.gatewayBaseUrl = '';
    vi.mocked(apiClient.get).mockImplementation(async (url) => ({
      data:
        url === '/v1/portal/apis'
          ? {
              apis: [
                {
                  id: sub.api_id,
                  name: sub.api_id,
                  tenant_id: sub.tenant_id,
                  version: sub.api_version,
                  status: 'published',
                  tags: ['api-key'],
                },
              ],
            }
          : { items: [], total_pages: 1 },
    }));
    vi.mocked(apiClient.post).mockImplementation(async (url) => ({
      data:
        url === '/v1/applications'
          ? {
              id: 'app',
              name: 'test',
              security_profile: 'api_key',
              tenant_id: 'demo-client',
              owner_id: 'owner',
              api_key: key,
            }
          : sub,
    }));
  });
  async function start() {
    const view = renderWithProviders(<OnboardingWizardPage />);
    fireEvent.click(screen.getByText('chooseUseCase.restApi'));
    fireEvent.change(screen.getByPlaceholderText('createApp.appNamePlaceholder'), {
      target: { value: 'Test' },
    });
    fireEvent.click(screen.getByText('createApp.submit'));
    fireEvent.click(await screen.findByText(sub.api_id));
    expect(screen.queryByText('subscribeApi.skip')).toBeNull();
    expect(apiClient.post).toHaveBeenCalledWith(
      '/v1/applications',
      expect.objectContaining({ security_profile: 'api_key' })
    );
    return view;
  }
  it('posts once, shows the real gateway call and discards the creation response', async () => {
    const view = await start();
    const button = screen.getByText('subscribeApi.continue');
    fireEvent.click(button);
    fireEvent.click(button);
    expect(await screen.findByText(/\/apis\/demo-api-client\/get/)).toHaveTextContent(
      'http://localhost:8081'
    );
    expect(screen.getByText(key)).toBeInTheDocument();
    expect(apiClient.post).toHaveBeenCalledTimes(2);
    expect(apiClient.post).toHaveBeenCalledWith(
      '/v1/subscriptions',
      expect.objectContaining({
        application_id: 'app',
        api_id: sub.api_id,
        tenant_id: 'demo-client',
        api_version: '1.0.0',
        plan_id: undefined,
      })
    );
    view.unmount();
    await waitFor(() =>
      expect(
        JSON.stringify(
          view.queryClient
            .getMutationCache()
            .getAll()
            .map((m) => m.state)
        )
      ).not.toContain(key)
    );
  });
  it.each(['pending', 'failed'])(
    'blocks %s and reconciles without another POST',
    async (status) => {
      await start();
      vi.mocked(apiClient.get).mockResolvedValueOnce({
        data: { items: [{ ...sub, provisioning_status: status }], total_pages: 1 },
      });
      fireEvent.click(screen.getByText('subscribeApi.continue'));
      expect(await screen.findByRole('alert')).toBeInTheDocument();
      expect(screen.queryByText('firstCall.title')).toBeNull();
      vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { items: [sub], total_pages: 1 } });
      fireEvent.click(screen.getByText('subscribeApi.continue'));
      expect(await screen.findByText(/\/apis\/demo-api-client\/get/)).toBeInTheDocument();
      expect(apiClient.post).toHaveBeenCalledTimes(1);
    }
  );
  it.each([
    'https://unrelated.example.org',
    'http://localhost:9000',
    'http://localhost:8081/other',
    '',
  ])('rejects an invalid MCP fallback %s', async (address) => {
    config.mcp.baseUrl = address;
    await start();
    fireEvent.click(screen.getByText('subscribeApi.continue'));
    expect(await screen.findByText('firstCall.gatewayError')).toBeInTheDocument();
    expect(screen.queryByText(/curl/)).toBeNull();
  });
});
