import { fireEvent, screen, waitFor } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, beforeEach, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { ChatSettings } from '../../pages/ChatSettings';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const endpoint = '*/v1/tenants/:tenantId/chat/settings';
const settings = {
  chat_console_enabled: true,
  chat_portal_enabled: true,
  chat_daily_budget: 100_000,
};
const onSave = vi.fn();
const server = setupServer(
  http.get(endpoint, () => HttpResponse.json(settings)),
  http.put(endpoint, async ({ request }) => {
    const body = await request.json();
    onSave(body);
    return HttpResponse.json(body);
  })
);

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterAll(() => server.close());
beforeEach(() => {
  onSave.mockClear();
  vi.mocked(useAuth).mockReturnValue({ ...createAuthMock('tenant-admin'), register: vi.fn() });
});

it.each([
  ['2e5', 200_000],
  ['12.9', 12],
  ['-5', 0],
  ['', 0],
])('saves a daily chat budget of "%s" as %i', async (value, expected) => {
  renderWithProviders(<ChatSettings />);
  const budget = screen.getByRole('spinbutton');
  await waitFor(() => expect(budget).toBeEnabled());

  fireEvent.change(budget, { target: { value } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Settings' }));

  await screen.findByText('Settings saved successfully.');
  expect(onSave).toHaveBeenCalledWith({ ...settings, chat_daily_budget: expected });
});
