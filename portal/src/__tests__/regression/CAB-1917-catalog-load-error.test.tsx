/**
 * CAB-1917: a failed portal catalog request must surface as an error.
 * A resolved empty page is only the genuine empty catalog.
 */

import { type ReactNode } from 'react';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { renderHook, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { http, HttpResponse } from 'msw';

import { APICatalog } from '../../pages/apis/APICatalog';
import { useAPI, useAPIs } from '../../hooks/useAPIs';
import i18n from '../../i18n';
import { mockApis } from '../../test/mocks/data';
import { server } from '../../test/mocks/server';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => createAuthMock('tenant-admin'),
}));

vi.mock('../../contexts/EnvironmentContext', () => ({
  PortalEnvironmentProvider: ({ children }: { children: React.ReactNode }) => children,
  usePortalEnvironment: () => ({
    activeEnvironment: 'prod',
    activeConfig: { name: 'prod', label: 'Production', mode: 'full', color: 'red' },
    environments: [{ name: 'prod', label: 'Production', mode: 'full', color: 'red' }],
    endpoints: null,
    switchEnvironment: vi.fn(),
    loading: false,
    error: null,
  }),
}));

const CATALOG_URL = 'https://api.gostoa.dev/v1/portal/apis';

function emptyCatalog() {
  return HttpResponse.json({ apis: [], total: 0, page: 1, page_size: 20 });
}

beforeAll(() => server.listen({ onUnhandledRequest: 'bypass' }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

beforeEach(() => {
  i18n.addResourceBundle(
    'en',
    'catalog',
    {
      title: 'API Catalog',
      subtitle: 'Browse and discover available APIs',
      failedToLoad: 'Failed to load APIs',
      tryAgain: 'Try Again',
      noApisFound: 'No APIs Found',
      noApisYet: 'There are no published APIs available yet. Check back later!',
      loadingApis: 'Loading APIs...',
      gridView: 'Grid view',
      listView: 'List view',
      refresh: 'Refresh',
    },
    true,
    true
  );
});

describe('regression/CAB-1917 catalog load error', () => {
  it('keeps a successful catalog visible', async () => {
    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('list', { name: 'API catalog' })).toBeInTheDocument();
    expect(screen.getByText('weather-api')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Failed to load APIs' })).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'No APIs Found' })).not.toBeInTheDocument();
  });

  it('shows the empty catalog state when the server returns no APIs', async () => {
    server.use(http.get(CATALOG_URL, () => emptyCatalog()));

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'No APIs Found' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Failed to load APIs' })).not.toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'API catalog' })).not.toBeInTheDocument();
  });

  it('shows the catalog load error when the initial request returns HTTP 403', async () => {
    server.use(http.get(CATALOG_URL, () => new HttpResponse(null, { status: 403 })));

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'Failed to load APIs' })).toBeInTheDocument();
    expect(
      screen.getByText("You don't have permission to access this resource.")
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Try Again' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'No APIs Found' })).not.toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'API catalog' })).not.toBeInTheDocument();
  });

  it('shows the catalog error state on HTTP 500 instead of an empty list', async () => {
    server.use(http.get(CATALOG_URL, () => new HttpResponse(null, { status: 500 })));

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'Failed to load APIs' })).toBeInTheDocument();
    expect(
      screen.getByText('Something went wrong on our end. Please try again later.')
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Try Again' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'No APIs Found' })).not.toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'API catalog' })).not.toBeInTheDocument();
  });

  it('loads the catalog after clicking Try Again following an HTTP 500', async () => {
    server.use(
      http.get(CATALOG_URL, () => new HttpResponse(null, { status: 500 }), { once: true })
    );
    const user = userEvent.setup();

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'Failed to load APIs' })).toBeInTheDocument();
    await user.click(screen.getByRole('button', { name: 'Try Again' }));

    const catalog = await screen.findByRole('list', { name: 'API catalog' });
    expect(within(catalog).getByText('weather-api')).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Failed to load APIs' })).not.toBeInTheDocument();
  });

  it('retries the same catalog search after a filtered request returns HTTP 500', async () => {
    const search = 'weather';
    const [matchingApi] = mockApis;
    const requestedSearches: (string | null)[] = [];
    let shouldFailSearch = true;
    server.use(
      http.get(CATALOG_URL, ({ request }) => {
        const requestedSearch = new URL(request.url).searchParams.get('search');
        requestedSearches.push(requestedSearch);

        if (requestedSearch !== search) return emptyCatalog();
        if (shouldFailSearch) {
          shouldFailSearch = false;
          return new HttpResponse(null, { status: 500 });
        }

        return HttpResponse.json({ apis: [matchingApi], total: 1, page: 1, page_size: 12 });
      })
    );
    const user = userEvent.setup();

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'No APIs Found' })).toBeInTheDocument();
    expect(requestedSearches).toEqual([null]);

    await user.type(
      screen.getByRole('textbox', { name: 'Search APIs by name or description...' }),
      search
    );

    expect(await screen.findByRole('heading', { name: 'Failed to load APIs' })).toBeInTheDocument();
    expect(requestedSearches).toEqual([null, search]);

    await user.click(screen.getByRole('button', { name: 'Try Again' }));

    const catalog = await screen.findByRole('list', { name: 'API catalog' });
    expect(requestedSearches).toEqual([null, search, search]);
    expect(within(catalog).getByText(matchingApi.name)).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Failed to load APIs' })).not.toBeInTheDocument();
  });

  it('shows the empty catalog after retrying a failed request', async () => {
    server.use(
      http.get(CATALOG_URL, () => new HttpResponse(null, { status: 500 }), { once: true }),
      http.get(CATALOG_URL, () => emptyCatalog())
    );
    const user = userEvent.setup();

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'Failed to load APIs' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'No APIs Found' })).not.toBeInTheDocument();

    await user.click(screen.getByRole('button', { name: 'Try Again' }));

    expect(await screen.findByRole('heading', { name: 'No APIs Found' })).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Failed to load APIs' })).not.toBeInTheDocument();
  });

  it('shows the catalog error state when the network request fails', async () => {
    server.use(http.get(CATALOG_URL, () => HttpResponse.error()));

    renderWithProviders(<APICatalog />, { route: '/apis' });

    expect(await screen.findByRole('heading', { name: 'Failed to load APIs' })).toBeInTheDocument();
    expect(
      screen.getByText('Unable to connect to the server. Please check your connection.')
    ).toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'No APIs Found' })).not.toBeInTheDocument();
    expect(screen.queryByRole('list', { name: 'API catalog' })).not.toBeInTheDocument();
  });

  function createQueryWrapper() {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: 0 } },
    });

    function Wrapper({ children }: { children: ReactNode }) {
      return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
    }

    return { queryClient, wrapper: Wrapper };
  }

  it('exposes the 500 to useAPIs instead of a successful empty page', async () => {
    server.use(http.get(CATALOG_URL, () => new HttpResponse(null, { status: 500 })));
    const { wrapper } = createQueryWrapper();
    const { result } = renderHook(() => useAPIs(), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.isSuccess).toBe(false);
    expect(result.current.data).toBeUndefined();
  });

  it('reports an API detail HTTP 500 as an error without caching null', async () => {
    server.use(
      http.get(`${CATALOG_URL}/api-weather`, () => new HttpResponse(null, { status: 500 }))
    );
    const { queryClient, wrapper } = createQueryWrapper();
    const { result } = renderHook(() => useAPI('api-weather'), { wrapper });

    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(result.current.error?.message).toBe('Failed to fetch API');
    expect(result.current.data).toBeUndefined();
    expect(queryClient.getQueryData(['prod', 'api', 'api-weather'])).toBeUndefined();
  });
});

describe('regression/catalog-prefetch-environment', () => {
  const key = ['prod', 'api', 'api-weather'];

  async function hoverWeatherAPI() {
    const user = userEvent.setup();
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false, gcTime: Infinity } },
    });
    renderWithProviders(<APICatalog />, { route: '/apis', queryClient });
    await user.hover(await screen.findByText('weather-api'));
    return queryClient;
  }

  it('prefetches API details only under the active environment key', async () => {
    const queryClient = await hoverWeatherAPI();

    await waitFor(() => expect(queryClient.getQueryData(key)).toMatchObject({ id: 'api-weather' }));
    expect(queryClient.getQueryState(['api', 'api-weather'])).toBeUndefined();
  });

  it('leaves no cached data when the API lookup returns HTTP 500', async () => {
    server.use(
      http.get(`${CATALOG_URL}/api-weather`, () => new HttpResponse(null, { status: 500 }))
    );
    const queryClient = await hoverWeatherAPI();

    await waitFor(() => expect(queryClient.getQueryState(key)?.status).toBe('error'));
    expect(queryClient.getQueryData(key)).toBeUndefined();
  });
});
