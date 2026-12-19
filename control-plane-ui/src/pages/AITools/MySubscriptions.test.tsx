import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import type { PersonaRole } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const mockGetMySubscriptions = vi.fn();
const mockGetTool = vi.fn();
const mockUnsubscribeTool = vi.fn();

vi.mock('../../services/mcpGatewayApi', () => ({
  mcpGatewayService: {
    getMySubscriptions: (...args: unknown[]) => mockGetMySubscriptions(...args),
    getTool: (...args: unknown[]) => mockGetTool(...args),
    unsubscribeTool: (...args: unknown[]) => mockUnsubscribeTool(...args),
    setAuthToken: vi.fn(),
    clearAuthToken: vi.fn(),
  },
}));

vi.mock('@stoa/shared/components/EmptyState', () => ({
  EmptyState: ({ title }: { title?: string }) => <div data-testid="empty-state">{title}</div>,
}));

vi.mock('@stoa/shared/components/Skeleton', () => ({
  CardSkeleton: () => <div data-testid="card-skeleton" />,
}));

import { MySubscriptions } from './MySubscriptions';

describe('MySubscriptions', () => {
  const subscription = {
    id: 'sub-1',
    toolName: 'stoa_list_apis',
    status: 'active',
    usageCount: 42,
    subscribedAt: '2026-01-15T00:00:00Z',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockGetMySubscriptions.mockResolvedValue([]);
    mockGetTool.mockResolvedValue({ name: 'test', description: 'Test tool' });
    mockUnsubscribeTool.mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('renders the heading', async () => {
    renderWithProviders(<MySubscriptions />);
    expect(await screen.findByRole('heading', { name: /My Subscriptions/ })).toBeInTheDocument();
  });

  it('shows browse catalog link', async () => {
    renderWithProviders(<MySubscriptions />);
    expect(await screen.findByText(/Browse Catalog/)).toBeInTheDocument();
  });

  it('shows empty state when no subscriptions', async () => {
    renderWithProviders(<MySubscriptions />);
    await waitFor(() => {
      expect(screen.getByTestId('empty-state')).toBeInTheDocument();
    });
  });

  it('renders subscription data in table', async () => {
    mockGetMySubscriptions.mockResolvedValue([subscription]);
    renderWithProviders(<MySubscriptions />);
    expect(await screen.findByText('stoa_list_apis')).toBeInTheDocument();
  });

  it('shows and logs a generic message when loading subscriptions fails', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    mockGetMySubscriptions.mockRejectedValue(new Error('PRIVATE_MARKER'));
    renderWithProviders(<MySubscriptions />);

    expect(await screen.findByText('Failed to load subscriptions')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('PRIVATE_MARKER');
    expect(consoleError).toHaveBeenCalledExactlyOnceWith('Failed to load subscriptions');
  });

  it('silently keeps the subscription when tool details are unavailable', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    mockGetMySubscriptions.mockResolvedValue([subscription]);
    mockGetTool.mockRejectedValue(new Error('PRIVATE_MARKER'));
    renderWithProviders(<MySubscriptions />);

    expect(await screen.findByText('stoa_list_apis')).toBeInTheDocument();
    expect(mockGetTool).toHaveBeenCalledWith('stoa_list_apis');
    expect(document.body).not.toHaveTextContent('PRIVATE_MARKER');
    expect(screen.queryByText('Failed to load subscriptions')).not.toBeInTheDocument();
    expect(consoleError).not.toHaveBeenCalled();
  });

  it('removes the subscription after unsubscribing', async () => {
    mockGetMySubscriptions.mockResolvedValue([subscription]);
    renderWithProviders(<MySubscriptions />);
    fireEvent.click(await screen.findByRole('button', { name: 'Unsubscribe' }));

    expect(await screen.findByTestId('empty-state')).toBeInTheDocument();
    expect(mockUnsubscribeTool).toHaveBeenCalledExactlyOnceWith('sub-1');
    expect(screen.queryByText('stoa_list_apis')).not.toBeInTheDocument();
  });

  it('logs a generic message and allows retrying when unsubscribing fails', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    mockGetMySubscriptions.mockResolvedValue([subscription]);
    mockUnsubscribeTool.mockRejectedValue(new Error('PRIVATE_MARKER'));
    renderWithProviders(<MySubscriptions />);
    const button = await screen.findByRole('button', { name: 'Unsubscribe' });
    fireEvent.click(button);

    expect(button).toBeDisabled();
    await waitFor(() => expect(button).toBeEnabled());
    expect(mockUnsubscribeTool).toHaveBeenCalledExactlyOnceWith('sub-1');
    expect(consoleError).toHaveBeenCalledExactlyOnceWith('Failed to unsubscribe');
    expect(screen.getByText('stoa_list_apis')).toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('PRIVATE_MARKER');
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the page', async () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        renderWithProviders(<MySubscriptions />);
        expect(
          await screen.findByRole('heading', { name: /My Subscriptions/ })
        ).toBeInTheDocument();
      });
    }
  );
});
