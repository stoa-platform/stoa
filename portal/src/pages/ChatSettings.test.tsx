import { describe, it, expect, vi, beforeEach } from 'vitest';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderWithProviders, createAuthMock, type PersonaRole } from '../test/helpers';

const mockGetChatSettings = vi.fn();
const mockUpdateChatSettings = vi.fn();

vi.mock('../services/api', () => ({
  getChatSettings: (...args: unknown[]) => mockGetChatSettings(...args),
  updateChatSettings: (...args: unknown[]) => mockUpdateChatSettings(...args),
}));

vi.mock('../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

import { useAuth } from '../contexts/AuthContext';
import { ChatSettings } from './ChatSettings';

function createChatAuthMock(role: PersonaRole) {
  return { ...createAuthMock(role), register: vi.fn() };
}

const defaultSettings = {
  chat_console_enabled: true,
  chat_portal_enabled: true,
  chat_daily_budget: 100_000,
};

describe('ChatSettings', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createChatAuthMock('tenant-admin'));
    mockGetChatSettings.mockResolvedValue({ ...defaultSettings });
    mockUpdateChatSettings.mockResolvedValue({ ...defaultSettings });
  });

  it('renders the heading and description', async () => {
    renderWithProviders(<ChatSettings />);
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Save Settings' })).toBeEnabled()
    );
    expect(screen.getByRole('heading', { name: /chat agent settings/i })).toBeInTheDocument();
    expect(screen.getByText(/configure the ai chat agent/i)).toBeInTheDocument();
  });

  it('loads settings on mount', async () => {
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalledWith('oasis-gunters');
    });
  });

  it('renders portal and console toggles', async () => {
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });
    const switches = screen.getAllByRole('switch');
    expect(switches).toHaveLength(2);
  });

  it('renders daily budget input', async () => {
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });
    const input = screen.getByLabelText(/daily token budget/i);
    expect(input).toBeInTheDocument();
    expect(input).toHaveValue(100_000);
  });

  it('toggles portal switch on click', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });

    const portalSwitch = screen.getAllByRole('switch')[0];
    expect(portalSwitch).toHaveAttribute('aria-checked', 'true');

    await user.click(portalSwitch);
    expect(portalSwitch).toHaveAttribute('aria-checked', 'false');
  });

  it('toggles console switch on click', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });

    const consoleSwitch = screen.getAllByRole('switch')[1];
    expect(consoleSwitch).toHaveAttribute('aria-checked', 'true');

    await user.click(consoleSwitch);
    expect(consoleSwitch).toHaveAttribute('aria-checked', 'false');
  });

  it('saves settings on button click', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });

    await user.click(screen.getByRole('button', { name: /save settings/i }));

    await waitFor(() => {
      expect(mockUpdateChatSettings).toHaveBeenCalledWith('oasis-gunters', defaultSettings);
    });
    expect(screen.getByText(/settings saved successfully/i)).toBeInTheDocument();
  });

  describe.each([
    { type: 'Error', reason: new Error('PRIVATE_MARKER') },
    { type: 'string', reason: 'PRIVATE_MARKER' },
  ])('$type rejection', ({ reason }) => {
    it('shows the load failure and keeps the default settings available', async () => {
      mockGetChatSettings.mockRejectedValue(reason);
      renderWithProviders(<ChatSettings />);

      expect(await screen.findByText('Failed to load settings')).toBeInTheDocument();
      expect(document.body).not.toHaveTextContent('PRIVATE_MARKER');
      expect(screen.getByLabelText(/daily token budget/i)).toHaveValue(100_000);
      expect(screen.getByRole('button', { name: 'Save Settings' })).toBeEnabled();
      expect(screen.queryByText('Settings saved successfully.')).not.toBeInTheDocument();
    });

    it('shows the save failure and keeps edits available for retry', async () => {
      const user = userEvent.setup();
      mockUpdateChatSettings.mockRejectedValue(reason);
      renderWithProviders(<ChatSettings />);
      const saveButton = screen.getByRole('button', { name: 'Save Settings' });
      await waitFor(() => expect(saveButton).toBeEnabled());

      await user.click(screen.getAllByRole('switch')[0]);
      await user.click(saveButton);

      expect(await screen.findByText('Failed to save settings')).toBeInTheDocument();
      expect(document.body).not.toHaveTextContent('PRIVATE_MARKER');
      expect(screen.getAllByRole('switch')[0]).toHaveAttribute('aria-checked', 'false');
      expect(screen.getByRole('button', { name: 'Save Settings' })).toBeEnabled();
      expect(screen.queryByText('Settings saved successfully.')).not.toBeInTheDocument();
    });
  });

  it('shows "No tenant available" when user has no tenant', () => {
    const auth = createChatAuthMock('viewer');
    vi.mocked(useAuth).mockReturnValue({
      ...auth,
      user: { ...auth.user, tenant_id: '' },
    });
    renderWithProviders(<ChatSettings />);
    expect(screen.getByText(/no tenant available/i)).toBeInTheDocument();
  });

  it('disables save button while saving', async () => {
    const user = userEvent.setup();
    // Make updateChatSettings hang
    mockUpdateChatSettings.mockImplementation(
      () => new Promise((resolve) => setTimeout(() => resolve(defaultSettings), 500))
    );
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });

    await user.click(screen.getByRole('button', { name: /save settings/i }));
    expect(screen.getByText(/saving/i)).toBeInTheDocument();
  });

  it('updates budget when input changes', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ChatSettings />);
    await waitFor(() => {
      expect(mockGetChatSettings).toHaveBeenCalled();
    });

    const input = screen.getByLabelText(/daily token budget/i);
    await waitFor(() => expect(input).toBeEnabled());
    await user.clear(input);
    await user.type(input, '50000');
    expect(input).toHaveValue(50000);
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    'persona: %s',
    (role) => {
      it('renders the page', async () => {
        vi.mocked(useAuth).mockReturnValue(createChatAuthMock(role));
        renderWithProviders(<ChatSettings />);
        await waitFor(() => {
          expect(mockGetChatSettings).toHaveBeenCalled();
        });
        expect(screen.getByRole('heading', { name: /chat agent settings/i })).toBeInTheDocument();
      });
    }
  );
});
