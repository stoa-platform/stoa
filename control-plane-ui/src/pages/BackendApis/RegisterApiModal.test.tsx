import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createAuthMock } from '../../test/helpers';
import type { PersonaRole } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import { RegisterApiModal } from './RegisterApiModal';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const mockCreateBackendApi = vi.fn();

vi.mock('../../services/backendApisApi', () => ({
  backendApisService: {
    createBackendApi: (...args: unknown[]) => mockCreateBackendApi(...args),
  },
}));

const mockToast = { success: vi.fn(), error: vi.fn(), info: vi.fn() };
vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => mockToast,
}));

const defaultProps = {
  tenantId: 'tenant-1',
  onClose: vi.fn(),
  onCreated: vi.fn(),
};

function getForm(): HTMLFormElement {
  return document.querySelector('form')!;
}

describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
  '%s persona',
  (role) => {
    beforeEach(() => {
      vi.clearAllMocks();
      vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
      mockCreateBackendApi.mockResolvedValue({});
    });

    it('renders form with required fields', () => {
      render(<RegisterApiModal {...defaultProps} />);
      expect(screen.getByText('Register Backend API')).toBeInTheDocument();
      expect(screen.getByPlaceholderText('petstore-api')).toBeInTheDocument();
      expect(screen.getByPlaceholderText('https://api.example.com/v1')).toBeInTheDocument();
    });

    it('renders auth type selector with all options', () => {
      render(<RegisterApiModal {...defaultProps} />);
      const select = screen.getByDisplayValue('None');
      expect(select).toBeInTheDocument();
      // Check options exist
      const options = select.querySelectorAll('option');
      expect(options.length).toBe(5);
    });

    it('shows API Key config fields when selected', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.selectOptions(screen.getByDisplayValue('None'), 'api_key');
      expect(screen.getByText('API Key Configuration')).toBeInTheDocument();
      expect(screen.getByPlaceholderText('X-API-Key')).toBeInTheDocument();
    });

    it('shows Bearer Token field when selected', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.selectOptions(screen.getByDisplayValue('None'), 'bearer');
      expect(screen.getByPlaceholderText('Enter bearer token')).toBeInTheDocument();
    });

    it('shows Basic Auth fields when selected', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.selectOptions(screen.getByDisplayValue('None'), 'basic');
      expect(screen.getByText('Basic Auth Credentials')).toBeInTheDocument();
    });

    it('shows OAuth2 fields when selected', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.selectOptions(screen.getByDisplayValue('None'), 'oauth2_cc');
      // The heading appears alongside the option text — use getByRole heading
      expect(
        screen.getByPlaceholderText('https://auth.example.com/oauth/token')
      ).toBeInTheDocument();
    });

    it('calls onClose when cancel clicked', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.click(screen.getByText('Cancel'));
      expect(defaultProps.onClose).toHaveBeenCalled();
    });

    it('submits form with correct payload', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.type(screen.getByPlaceholderText('petstore-api'), 'my-api');
      await user.type(
        screen.getByPlaceholderText('https://api.example.com/v1'),
        'https://api.test.com'
      );

      // Submit via button click (button is connected to form via form attribute)
      await user.click(screen.getByRole('button', { name: /register api/i }));

      await waitFor(() => {
        expect(mockCreateBackendApi).toHaveBeenCalledWith(
          'tenant-1',
          expect.objectContaining({
            name: 'my-api',
            backend_url: 'https://api.test.com',
            auth_type: 'none',
          })
        );
      });
    });

    it('shows error on submit failure', async () => {
      mockCreateBackendApi.mockRejectedValue(new Error('Network error'));
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.type(screen.getByPlaceholderText('petstore-api'), 'my-api');
      await user.type(
        screen.getByPlaceholderText('https://api.example.com/v1'),
        'https://api.test.com'
      );

      fireEvent.submit(getForm());

      await waitFor(() => {
        expect(screen.getByText('Network error')).toBeInTheDocument();
      });
    });

    it('re-enables registration after rejection and retries with retained values', async () => {
      let rejectFirstRequest!: (error: Error) => void;
      const firstRequest = new Promise<never>((_, reject) => {
        rejectFirstRequest = reject;
      });
      mockCreateBackendApi.mockReturnValueOnce(firstRequest).mockResolvedValueOnce({});

      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      const name = screen.getByPlaceholderText('petstore-api');
      const backendUrl = screen.getByPlaceholderText('https://api.example.com/v1');
      await user.type(name, 'my-api');
      await user.type(backendUrl, 'https://api.test.com');

      await user.click(screen.getByRole('button', { name: 'Register API' }));
      expect(mockCreateBackendApi).toHaveBeenCalledTimes(1);
      expect(screen.getByRole('button', { name: 'Registering...' })).toBeDisabled();

      rejectFirstRequest(new Error('Network error'));
      expect(await screen.findByText('Network error')).toBeInTheDocument();

      const retryButton = screen.getByRole('button', { name: 'Register API' });
      expect(retryButton).toBeEnabled();
      expect(name).toHaveValue('my-api');
      expect(backendUrl).toHaveValue('https://api.test.com');
      expect(defaultProps.onCreated).not.toHaveBeenCalled();

      await user.click(retryButton);

      expect(mockCreateBackendApi).toHaveBeenCalledTimes(2);
      expect(mockCreateBackendApi).toHaveBeenNthCalledWith(
        2,
        'tenant-1',
        expect.objectContaining({ name: 'my-api', backend_url: 'https://api.test.com' })
      );
      await waitFor(() => expect(defaultProps.onCreated).toHaveBeenCalledTimes(1));
    });

    it('calls onCreated after successful submit', async () => {
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.type(screen.getByPlaceholderText('petstore-api'), 'my-api');
      await user.type(
        screen.getByPlaceholderText('https://api.example.com/v1'),
        'https://api.test.com'
      );

      fireEvent.submit(getForm());

      await waitFor(() => {
        expect(defaultProps.onCreated).toHaveBeenCalled();
      });
    });

    it('shows loading state during submit', async () => {
      mockCreateBackendApi.mockImplementation(() => new Promise(() => {}));
      const user = userEvent.setup();
      render(<RegisterApiModal {...defaultProps} />);

      await user.type(screen.getByPlaceholderText('petstore-api'), 'my-api');
      await user.type(
        screen.getByPlaceholderText('https://api.example.com/v1'),
        'https://api.test.com'
      );

      fireEvent.submit(getForm());

      await waitFor(() => {
        expect(screen.getByText('Registering...')).toBeInTheDocument();
      });
    });
  }
);
