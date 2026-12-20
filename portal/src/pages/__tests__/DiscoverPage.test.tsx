// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import type { useMarketplace } from '../../hooks/useMarketplace';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import type { MarketplaceFilters } from '../../types';
import { DiscoverPage } from '../discover/DiscoverPage';

type MarketplaceResult = Pick<
  ReturnType<typeof useMarketplace>,
  'data' | 'isLoading' | 'isError' | 'refetch'
>;

const mockMarketplace = vi.fn<(filters?: MarketplaceFilters) => MarketplaceResult>();
const mockRefetch = vi.fn();
const mockAuth = vi.fn();

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => mockAuth(),
}));

vi.mock('../../hooks/useMarketplace', () => ({
  useMarketplace: (filters?: MarketplaceFilters) => mockMarketplace(filters),
  useFeaturedItems: () => ({ data: [] }),
}));

vi.mock('../../hooks/useAPIs', () => ({
  useUniverses: () => ({ data: [] }),
  useAPITags: () => ({ data: [] }),
}));

vi.mock('../../hooks/useFavorites', () => ({
  useFavorites: () => ({ data: { favorites: [] } }),
}));

vi.mock('../../services/apiCatalog', () => ({
  apiCatalogService: { getAPI: vi.fn() },
}));

// The decorative loading icon has no accessible name in the page.
vi.mock('lucide-react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('lucide-react')>()),
  Loader2: () => <span data-testid="marketplace-loading-indicator" />,
}));

const marketplaceData = {
  items: [
    {
      id: 'api-payments',
      type: 'api',
      name: 'payments',
      displayName: 'Payments API',
      description: 'Process payments.',
      category: 'finance',
      tags: [],
      status: 'published',
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
    },
    {
      id: 'mcp-analytics',
      type: 'mcp-server',
      name: 'analytics',
      displayName: 'Analytics Tools',
      description: 'Explore metrics.',
      category: 'analytics',
      tags: [],
      status: 'active',
      createdAt: '2026-01-01T00:00:00Z',
      updatedAt: '2026-01-01T00:00:00Z',
    },
  ],
  total: 2,
  stats: {
    totalAPIs: 1,
    totalMCPServers: 1,
    totalItems: 2,
    categories: [
      { id: 'finance', name: 'Finance', count: 1 },
      { id: 'analytics', name: 'Analytics', count: 1 },
    ],
  },
} satisfies NonNullable<MarketplaceResult['data']>;

const marketplaceResult: MarketplaceResult = {
  data: marketplaceData,
  isLoading: false,
  isError: false,
  refetch: mockRefetch,
};

const paginatedResult: MarketplaceResult = {
  ...marketplaceResult,
  data: { ...marketplaceData, total: 13 },
};

describe('DiscoverPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockAuth.mockReturnValue(createAuthMock('viewer'));
    mockMarketplace.mockReturnValue(marketplaceResult);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('shows a loading indicator and disables refresh while the marketplace loads', () => {
    mockMarketplace.mockReturnValue({ ...marketplaceResult, data: undefined, isLoading: true });

    renderWithProviders(<DiscoverPage />);

    expect(screen.getByTestId('marketplace-loading-indicator')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Refresh' })).toBeDisabled();
  });

  it('shows the error and retries the marketplace request', async () => {
    const user = userEvent.setup();
    mockMarketplace.mockReturnValue({ ...marketplaceResult, data: undefined, isError: true });
    renderWithProviders(<DiscoverPage />);

    expect(screen.getByRole('heading', { name: 'Failed to load items' })).toBeVisible();
    expect(mockRefetch).not.toHaveBeenCalled();

    await user.click(screen.getByRole('button', { name: 'Try again' }));

    expect(mockRefetch).toHaveBeenCalledTimes(1);
  });

  it('renders the title of each marketplace item', () => {
    renderWithProviders(<DiscoverPage />);

    expect(screen.getByRole('heading', { name: 'Payments API' })).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Analytics Tools' })).toBeVisible();
  });

  it('resets to page one when the input changes and applies the search after 300 ms', () => {
    vi.useFakeTimers();
    mockMarketplace.mockReturnValue(paginatedResult);
    renderWithProviders(<DiscoverPage />);

    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(screen.getByText('Page 2 of 2')).toBeVisible();

    const search = screen.getByRole('textbox', { name: 'Search APIs, AI tools, and more' });
    fireEvent.change(search, { target: { value: 'payment' } });

    expect(search).toHaveValue('payment');
    expect(screen.getByText('Page 1 of 2')).toBeVisible();
    act(() => {
      vi.advanceTimersByTime(299);
    });
    expect(mockMarketplace).not.toHaveBeenCalledWith(
      expect.objectContaining({ search: expect.any(String) })
    );

    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(mockMarketplace).toHaveBeenLastCalledWith(
      expect.objectContaining({ search: 'payment', page: 1 })
    );
  });

  it('passes the selected category to the marketplace', async () => {
    const user = userEvent.setup();
    renderWithProviders(<DiscoverPage />);

    const category = screen.getByRole('combobox', { name: 'Category' });
    await user.selectOptions(category, 'finance');

    expect(category).toHaveValue('finance');
    expect(mockMarketplace).toHaveBeenLastCalledWith(
      expect.objectContaining({ category: 'finance' })
    );
  });

  it('passes the selected audience to the marketplace', async () => {
    mockAuth.mockReturnValue(createAuthMock('devops'));
    const user = userEvent.setup();
    renderWithProviders(<DiscoverPage />);
    await user.selectOptions(screen.getByRole('combobox', { name: 'Audience' }), 'Internal');
    expect(mockMarketplace.mock.lastCall?.[0]).toMatchObject({ audience: 'internal' });
    expect(screen.queryByText('My Favorites')).not.toBeInTheDocument();
  });

  it('requests the next and previous pages within the available range', async () => {
    const user = userEvent.setup();
    mockMarketplace.mockReturnValue(paginatedResult);
    renderWithProviders(<DiscoverPage />);

    const previous = screen.getByRole('button', { name: 'Previous' });
    const next = screen.getByRole('button', { name: 'Next' });

    expect(screen.getByText('Page 1 of 2')).toBeVisible();
    expect(previous).toBeDisabled();

    await user.click(next);

    expect(screen.getByText('Page 2 of 2')).toBeVisible();
    expect(mockMarketplace).toHaveBeenLastCalledWith(expect.objectContaining({ page: 2 }));
    expect(next).toBeDisabled();

    await user.click(previous);

    expect(screen.getByText('Page 1 of 2')).toBeVisible();
    expect(mockMarketplace).toHaveBeenLastCalledWith(expect.objectContaining({ page: 1 }));
    expect(previous).toBeDisabled();
  });
});
