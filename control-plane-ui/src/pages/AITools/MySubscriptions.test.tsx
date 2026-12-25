import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { fireEvent, screen, waitFor } from '@testing-library/react';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import type { PersonaRole } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const mockGetMySubscriptions = vi.fn();
const mockUnsubscribeTool = vi.fn();

vi.mock('../../services/mcpGatewayApi', () => ({
  mcpGatewayService: {
    getMySubscriptions: (...args: unknown[]) => mockGetMySubscriptions(...args),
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
    server_id: 'server-1',
    server: { display_name: 'Orders server', description: 'Reads orders' },
    status: 'active',
    usage_count: 42,
    created_at: '2026-01-15T00:00:00Z',
  };

  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockGetMySubscriptions.mockResolvedValue([]);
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
    expect(await screen.findByText('Orders server')).toBeInTheDocument();
    expect(screen.getByText('42 calls')).toBeInTheDocument();
  });

  it('shows and logs a generic message when loading subscriptions fails', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    mockGetMySubscriptions.mockRejectedValue(new Error('PRIVATE_MARKER'));
    renderWithProviders(<MySubscriptions />);

    expect(await screen.findByText('Failed to load subscriptions')).toBeInTheDocument();
    expect(screen.queryByTestId('empty-state')).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent('PRIVATE_MARKER');
    expect(consoleError).toHaveBeenCalledExactlyOnceWith('Failed to load subscriptions');
  });

  it('shows the subscription as revoked after unsubscribing', async () => {
    mockGetMySubscriptions.mockResolvedValue([subscription]);
    renderWithProviders(<MySubscriptions />);
    fireEvent.click(await screen.findByRole('button', { name: 'Unsubscribe from Orders server' }));

    expect(await screen.findByText('revoked')).toBeInTheDocument();
    expect(mockUnsubscribeTool).toHaveBeenCalledExactlyOnceWith('sub-1');
    expect(screen.queryByRole('button', { name: /Unsubscribe/ })).not.toBeInTheDocument();
  });

  it('logs a generic message and allows retrying when unsubscribing fails', async () => {
    const consoleError = vi.spyOn(console, 'error').mockImplementation(() => {});
    mockGetMySubscriptions.mockResolvedValue([subscription]);
    mockUnsubscribeTool.mockRejectedValue(new Error('PRIVATE_MARKER'));
    renderWithProviders(<MySubscriptions />);
    const button = await screen.findByRole('button', { name: 'Unsubscribe from Orders server' });
    fireEvent.click(button);

    expect(button).toBeDisabled();
    await waitFor(() => expect(button).toBeEnabled());
    expect(mockUnsubscribeTool).toHaveBeenCalledExactlyOnceWith('sub-1');
    expect(consoleError).toHaveBeenCalledExactlyOnceWith('Failed to unsubscribe');
    expect(screen.getByText('Orders server')).toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent('Failed to cancel the subscription');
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
