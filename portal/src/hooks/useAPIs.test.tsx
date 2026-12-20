/**
 * Tests for API catalog hooks
 */

import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, renderHook, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { ReactNode } from 'react';
import { mockAPI } from '../test/helpers';
import {
  useAPIs,
  useAPI,
  useOpenAPISpec,
  useAPICategories,
  useUniverses,
  useAPITags,
} from './useAPIs';

vi.mock('../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({
    activeEnvironment: 'dev',
    activeConfig: { name: 'dev', label: 'Development', mode: 'full', color: 'green' },
    environments: [],
    endpoints: null,
    switchEnvironment: vi.fn(),
    loading: false,
    error: null,
  }),
}));

vi.mock('../services/apiCatalog', () => ({
  apiCatalogService: {
    listAPIs: vi.fn(),
    getAPI: vi.fn(),
    getOpenAPISpec: vi.fn(),
    getCategories: vi.fn(),
    getUniverses: vi.fn(),
    getTags: vi.fn(),
  },
}));

import { apiCatalogService } from '../services/apiCatalog';

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
}

describe('useAPIs', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('should fetch APIs list', async () => {
    vi.mocked(apiCatalogService.listAPIs).mockResolvedValueOnce({
      items: [{ id: 'api-1', name: 'Payments' }],
      total: 1,
      page: 1,
      pageSize: 20,
      totalPages: 1,
    } as any);

    const { result } = renderHook(() => useAPIs(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data?.items).toHaveLength(1);
  });

  it('should pass params to listAPIs', async () => {
    vi.mocked(apiCatalogService.listAPIs).mockResolvedValueOnce({
      items: [],
      total: 0,
      page: 1,
      pageSize: 10,
      totalPages: 0,
    } as any);

    const params = { page: 2, pageSize: 10, category: 'finance' };
    const { result } = renderHook(() => useAPIs(params), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(apiCatalogService.listAPIs).toHaveBeenCalledWith(params);
  });

  it('reports a refetch error while retaining the last successful catalog page', async () => {
    const catalogPage = {
      items: [mockAPI()],
      total: 1,
      page: 1,
      pageSize: 20,
      totalPages: 1,
    };
    const refetchError = new Error('Catalog refresh failed');
    vi.mocked(apiCatalogService.listAPIs)
      .mockResolvedValueOnce(catalogPage)
      .mockRejectedValueOnce(refetchError);

    const { result } = renderHook(() => useAPIs(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(result.current.data).toEqual(catalogPage);

    await act(async () => {
      await result.current.refetch();
    });

    await waitFor(() => expect(result.current.isRefetchError).toBe(true));
    expect(result.current.error).toBe(refetchError);
    expect(result.current.data).toEqual(catalogPage);
  });
});

describe('useAPI', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('should fetch a single API', async () => {
    vi.mocked(apiCatalogService.getAPI).mockResolvedValueOnce({
      id: 'api-1',
      name: 'Payments',
    } as any);

    const { result } = renderHook(() => useAPI('api-1'), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data?.id).toBe('api-1');
  });

  it('should not fetch when id is undefined', () => {
    const { result } = renderHook(() => useAPI(undefined), { wrapper: createWrapper() });

    expect(result.current.fetchStatus).toBe('idle');
  });
});

describe('useOpenAPISpec', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('should fetch OpenAPI spec for an API', async () => {
    const mockSpec = { openapi: '3.0.0', info: { title: 'Payments', version: '1.0' } };
    vi.mocked(apiCatalogService.getOpenAPISpec).mockResolvedValueOnce(mockSpec);

    const { result } = renderHook(() => useOpenAPISpec('api-1'), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual(mockSpec);
    expect(apiCatalogService.getOpenAPISpec).toHaveBeenCalledWith('api-1');
  });

  it('should not fetch when id is undefined', () => {
    const { result } = renderHook(() => useOpenAPISpec(undefined), {
      wrapper: createWrapper(),
    });

    expect(result.current.fetchStatus).toBe('idle');
    expect(apiCatalogService.getOpenAPISpec).not.toHaveBeenCalled();
  });
});

describe('useAPICategories', () => {
  it('should fetch categories', async () => {
    vi.mocked(apiCatalogService.getCategories).mockResolvedValueOnce(['finance', 'crm']);

    const { result } = renderHook(() => useAPICategories(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual(['finance', 'crm']);
  });
});

describe('useUniverses', () => {
  it('should fetch universes', async () => {
    vi.mocked(apiCatalogService.getUniverses).mockResolvedValueOnce([
      { id: 'u1', label: 'Finance' },
    ]);

    const { result } = renderHook(() => useUniverses(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toHaveLength(1);
  });
});

describe('useAPITags', () => {
  it('should fetch tags', async () => {
    vi.mocked(apiCatalogService.getTags).mockResolvedValueOnce(['payments', 'crm']);

    const { result } = renderHook(() => useAPITags(), { wrapper: createWrapper() });

    await waitFor(() => expect(result.current.isSuccess).toBe(true));

    expect(result.current.data).toEqual(['payments', 'crm']);
  });
});
