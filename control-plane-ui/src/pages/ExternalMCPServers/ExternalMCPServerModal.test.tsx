import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { mockExternalMCPServer, createAuthMock } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import type { PersonaRole } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

vi.mock('../../services/externalMcpServersApi', () => ({
  externalMcpServersService: {
    testConnection: vi.fn().mockResolvedValue({ success: true, latency_ms: 100 }),
  },
}));

import { ExternalMCPServerModal } from './ExternalMCPServerModal';

describe('ExternalMCPServerModal', () => {
  const onClose = vi.fn();
  const onSubmit = vi.fn().mockResolvedValue(undefined);

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
  });

  it('renders create mode title when no server prop', () => {
    render(<ExternalMCPServerModal onClose={onClose} onSubmit={onSubmit} />);
    expect(screen.getByText(/Add External MCP Server/i)).toBeInTheDocument();
  });

  it('renders edit mode title when server prop provided', () => {
    render(
      <ExternalMCPServerModal
        server={mockExternalMCPServer()}
        onClose={onClose}
        onSubmit={onSubmit}
      />
    );
    expect(screen.getByText(/Edit External MCP Server/i)).toBeInTheDocument();
  });

  it('renders all required form fields', () => {
    render(<ExternalMCPServerModal onClose={onClose} onSubmit={onSubmit} />);
    expect(screen.getByText('Name')).toBeInTheDocument();
    expect(screen.getByText('Display Name')).toBeInTheDocument();
    expect(screen.getByText('Base URL')).toBeInTheDocument();
    expect(screen.getByText('Transport')).toBeInTheDocument();
  });

  it('renders save and cancel buttons', () => {
    render(<ExternalMCPServerModal onClose={onClose} onSubmit={onSubmit} />);
    expect(screen.getByText('Cancel')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Create Server/i })).toBeInTheDocument();
  });

  it('pre-fills form fields in edit mode', () => {
    render(
      <ExternalMCPServerModal
        server={mockExternalMCPServer({ base_url: 'https://mcp.linear.app/sse' })}
        onClose={onClose}
        onSubmit={onSubmit}
      />
    );
    expect(screen.getByDisplayValue('Linear')).toBeInTheDocument();
    expect(screen.getByDisplayValue('https://mcp.linear.app/sse')).toBeRequired();
  });

  it('shows stored credentials and sensitive URLs as placeholders without resubmitting them', async () => {
    const maskedUrl = 'https://********@mcp.linear.app?********';
    render(
      <ExternalMCPServerModal
        server={mockExternalMCPServer({ has_credentials: true, base_url: maskedUrl })}
        onClose={onClose}
        onSubmit={onSubmit}
      />
    );

    const baseUrl = screen.getByPlaceholderText(maskedUrl);
    const bearerToken = screen.getByPlaceholderText('********');
    expect(baseUrl).toHaveValue('');
    expect(bearerToken).toHaveAttribute('type', 'password');
    expect(bearerToken).toHaveValue('');

    fireEvent.click(screen.getByRole('button', { name: 'Update Server' }));

    await waitFor(() => expect(onSubmit).toHaveBeenCalledOnce());
    const payload = JSON.parse(JSON.stringify(onSubmit.mock.calls[0][0]));
    expect(payload).not.toHaveProperty('credentials');
    expect(payload).not.toHaveProperty('base_url');
  });

  it('submits explicitly entered replacement credentials and URL', async () => {
    render(
      <ExternalMCPServerModal
        server={mockExternalMCPServer({
          has_credentials: true,
          base_url: 'https://mcp.linear.app?********',
        })}
        onClose={onClose}
        onSubmit={onSubmit}
      />
    );
    fireEvent.change(screen.getByPlaceholderText('https://mcp.linear.app?********'), {
      target: { value: 'https://new.example.test/mcp' },
    });
    fireEvent.change(screen.getByPlaceholderText('********'), {
      target: { value: 'new-test-credential' },
    });
    fireEvent.click(screen.getByRole('button', { name: 'Update Server' }));

    await waitFor(() =>
      expect(onSubmit).toHaveBeenCalledWith(
        expect.objectContaining({
          base_url: 'https://new.example.test/mcp',
          credentials: { bearer_token: 'new-test-credential' },
        })
      )
    );
  });

  it('rejects a pasted masked URL before submitting', async () => {
    const maskedUrl = 'https://mcp.example.test/********';
    render(
      <ExternalMCPServerModal
        server={mockExternalMCPServer({ base_url: maskedUrl })}
        onClose={onClose}
        onSubmit={onSubmit}
      />
    );

    fireEvent.change(screen.getByPlaceholderText(maskedUrl), { target: { value: maskedUrl } });
    fireEvent.click(screen.getByRole('button', { name: 'Update Server' }));

    expect(await screen.findByText('Enter the full base URL.')).toBeInTheDocument();
    expect(onSubmit).not.toHaveBeenCalled();
  });

  it('renders transport options', () => {
    render(<ExternalMCPServerModal onClose={onClose} onSubmit={onSubmit} />);
    expect(screen.getByText(/SSE/)).toBeInTheDocument();
    expect(screen.getByText(/HTTP/)).toBeInTheDocument();
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the modal', () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        render(<ExternalMCPServerModal onClose={onClose} onSubmit={onSubmit} />);
        expect(screen.getByText(/Add External MCP Server/i)).toBeInTheDocument();
      });
    }
  );
});
