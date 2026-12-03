/**
 * MySubscriptions Tests - CAB-1167
 *
 * Tests for the subscriptions management page with server and tool subscriptions.
 */

import { screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll } from 'vitest';
import {
  renderWithProviders,
  createAuthMock,
  mockServerSubscription,
  type PersonaRole,
} from '../../../test/helpers';
import { MySubscriptions } from '../../subscriptions/MySubscriptions';

const server = setupServer(
  http.get('*/v1/subscriptions/my', () =>
    HttpResponse.json({ items: [], total: 0, page: 1, page_size: 20, total_pages: 0 })
  )
);

// Mock AuthContext at module level
const mockAuth = vi.fn();
vi.mock('../../../contexts/AuthContext', () => ({
  useAuth: () => mockAuth(),
}));

// Mock services
const mockGetMyServerSubscriptions = vi.fn();
vi.mock('../../../services/mcpServers', () => ({
  mcpServersService: {
    getMyServerSubscriptions: () => mockGetMyServerSubscriptions(),
  },
}));

// Mock hooks
const mockSubscriptionsData = vi.fn();
const mockRevokeMutation = vi.fn();

vi.mock('../../../hooks/useSubscriptions', () => ({
  useSubscriptions: () => ({
    data: mockSubscriptionsData(),
    isLoading: false,
    isError: false,
    error: null,
  }),
  useRevokeSubscription: () => ({
    mutateAsync: mockRevokeMutation,
  }),
}));

// Mock shared components
vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  ConfirmDialog: ({ open, onCancel }: { open: boolean; onCancel: () => void }) =>
    open ? (
      <div data-testid="confirm-dialog">
        <button onClick={onCancel}>Cancel</button>
      </div>
    ) : null,
}));

vi.mock('@stoa/shared/components/Toast', () => ({
  useToastActions: () => ({
    success: vi.fn(),
    error: vi.fn(),
  }),
}));

// Mock subscription components
vi.mock('../../../components/subscriptions/ExportConfigModal', () => ({
  ExportConfigModal: ({ isOpen, onClose }: { isOpen: boolean; onClose: () => void }) =>
    isOpen ? (
      <div data-testid="export-config-modal">
        <button onClick={onClose}>Close</button>
      </div>
    ) : null,
}));

// Mock skeletons
vi.mock('../../../components/skeletons', () => ({
  StatCardWithIconSkeleton: () => <div data-testid="stat-skeleton">Loading...</div>,
  ServerCardSkeletonGrid: () => <div data-testid="card-skeleton-grid">Loading...</div>,
}));

describe('MySubscriptions', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  beforeEach(() => {
    vi.clearAllMocks();
    mockAuth.mockReturnValue(createAuthMock('tenant-admin'));
    mockGetMyServerSubscriptions.mockResolvedValue([]);
    mockSubscriptionsData.mockReturnValue({ subscriptions: [] });
  });

  it('renders the page heading', async () => {
    renderWithProviders(<MySubscriptions />);
    await waitFor(() => {
      expect(screen.getByText('My Subscriptions')).toBeInTheDocument();
    });
  });

  it('renders tabs for servers and tools', async () => {
    renderWithProviders(<MySubscriptions />);
    await waitFor(() => {
      expect(screen.getByText('MCP Servers')).toBeInTheDocument();
      expect(screen.getByText('Individual Tools')).toBeInTheDocument();
    });
  });

  it('selects only the Individual Tools tab when activated with Enter', async () => {
    const user = userEvent.setup();
    renderWithProviders(<MySubscriptions />);

    const tabList = await screen.findByRole('tablist', { name: 'Subscription tabs' });
    const tabs = within(tabList);
    const serversTab = tabs.getByRole('tab', { name: 'MCP Servers' });
    const toolsTab = tabs.getByRole('tab', { name: 'Individual Tools' });
    const apiTab = tabs.getByRole('tab', { name: 'API Subscriptions' });
    expect(tabs.getAllByRole('tab', { selected: true })).toEqual([serversTab]);

    toolsTab.focus();
    expect(toolsTab).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(tabs.getAllByRole('tab', { selected: true })).toEqual([toolsTab]);
    expect(serversTab).toHaveAttribute('aria-selected', 'false');
    expect(apiTab).toHaveAttribute('aria-selected', 'false');
  });

  it('renders stats cards', async () => {
    renderWithProviders(<MySubscriptions />);
    await waitFor(() => {
      expect(screen.getAllByText('Active Subscriptions')[0]).toBeInTheDocument();
      expect(screen.getByText('Server Subscriptions')).toBeInTheDocument();
      expect(screen.getByText('Total API Calls')).toBeInTheDocument();
    });
  });

  it('shows empty state when no server subscriptions', async () => {
    renderWithProviders(<MySubscriptions />);
    await waitFor(() => {
      expect(screen.getByText('No Server Subscriptions')).toBeInTheDocument();
      expect(screen.getByText('Browse MCP Servers')).toBeInTheDocument();
    });
  });

  it('renders server subscriptions when data exists', async () => {
    const mockSub = mockServerSubscription({ id: 'sub-1' });
    mockGetMyServerSubscriptions.mockResolvedValue([mockSub]);

    renderWithProviders(<MySubscriptions />);

    await waitFor(() => {
      expect(screen.getByText(mockSub.server.displayName)).toBeInTheDocument();
    });
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      beforeEach(() => {
        vi.clearAllMocks();
        mockAuth.mockReturnValue(createAuthMock(role));
        mockGetMyServerSubscriptions.mockResolvedValue([]);
        mockSubscriptionsData.mockReturnValue({ subscriptions: [] });
      });

      it('renders the page without error', async () => {
        renderWithProviders(<MySubscriptions />);
        await waitFor(() => {
          expect(screen.getByText('My Subscriptions')).toBeInTheDocument();
        });
      });

      it('shows stats cards', async () => {
        renderWithProviders(<MySubscriptions />);
        await waitFor(() => {
          expect(screen.getAllByText('Active Subscriptions')[0]).toBeInTheDocument();
        });
      });
    }
  );
});
