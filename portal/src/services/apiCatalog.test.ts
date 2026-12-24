import { AxiosError, AxiosHeaders } from 'axios';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { apiClient } from './api';
import { apiCatalogService } from './apiCatalog';

vi.mock('./api', () => ({
  apiClient: {
    get: vi.fn(),
  },
}));

function httpError(status: number): AxiosError {
  const config = {
    headers: new AxiosHeaders({ Authorization: 'Bearer synthetic-catalog-token' }),
    url: '/v1/portal/apis?search=synthetic-catalog-query',
  };
  return new AxiosError(
    `Request failed with status code ${status}`,
    'ERR_BAD_RESPONSE',
    config,
    {},
    {
      status,
      statusText: 'error',
      headers: {},
      config,
      data: { detail: 'synthetic-catalog-detail' },
    }
  );
}

function networkError(): AxiosError {
  const error = new AxiosError('Network Error', 'ERR_NETWORK');
  error.request = {};
  return error;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.spyOn(console, 'error').mockImplementation(() => {});
  vi.spyOn(console, 'warn').mockImplementation(() => {});
});

afterEach(() => {
  vi.restoreAllMocks();
});

describe('apiCatalogService.listAPIs', () => {
  it('reads a null date as a missing one', async () => {
    const api = { id: 'a', name: 'a', created_at: null, updated_at: null };
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: { apis: [api], total: 1 } });

    const [item] = (await apiCatalogService.listAPIs()).items;
    expect([item.createdAt, item.updatedAt]).toEqual([undefined, undefined]);
  });

  it('returns a real empty catalog when the server responds with no APIs', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: { apis: [], total: 0, page: 1, page_size: 20 },
    });

    await expect(apiCatalogService.listAPIs()).resolves.toEqual({
      items: [],
      total: 0,
      page: 1,
      pageSize: 20,
      totalPages: 0,
    });
  });

  it('maps a successful catalog page', async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({
      data: {
        apis: [
          {
            id: 'api-weather',
            name: 'weather-api',
            display_name: 'Weather API',
            version: '2.0.0',
            description: 'Real-time weather',
            tenant_id: 'oasis-gunters',
            status: 'published',
            is_promoted: true,
          },
        ],
        total: 1,
        page: 1,
        page_size: 20,
      },
    });

    const page = await apiCatalogService.listAPIs({ page: 1, pageSize: 20 });

    expect(page.total).toBe(1);
    expect(page.items).toEqual([
      expect.objectContaining({
        id: 'api-weather',
        name: 'weather-api',
        tenantId: 'oasis-gunters',
      }),
    ]);
  });

  it('rejects a 500 instead of resolving an empty catalog', async () => {
    const error = httpError(500);
    vi.mocked(apiClient.get).mockRejectedValueOnce(error);

    await expect(apiCatalogService.listAPIs()).rejects.toBe(error);
    expect(console.error).not.toHaveBeenCalled();
    expect(console.warn).not.toHaveBeenCalled();
  });

  it('rejects a network failure instead of resolving an empty catalog', async () => {
    const error = networkError();
    vi.mocked(apiClient.get).mockRejectedValueOnce(error);

    await expect(apiCatalogService.listAPIs()).rejects.toBe(error);
  });

  it('rejects 401 and 403 so authorization failures stay observable', async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(httpError(401));
    await expect(apiCatalogService.listAPIs()).rejects.toMatchObject({
      response: { status: 401 },
    });

    vi.mocked(apiClient.get).mockRejectedValueOnce(httpError(403));
    await expect(apiCatalogService.listAPIs()).rejects.toMatchObject({
      response: { status: 403 },
    });
  });
});

describe('apiCatalogService request failures', () => {
  it('returns null and logs only a fixed error for an API', async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(httpError(500));

    await expect(apiCatalogService.getAPI('api-weather')).resolves.toBeNull();
    expect(console.error).toHaveBeenCalledExactlyOnceWith('Failed to fetch API');
    expect(console.warn).not.toHaveBeenCalled();
  });

  it('returns null and logs only a fixed warning for an OpenAPI spec', async () => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(httpError(500));

    await expect(apiCatalogService.getOpenAPISpec('api-weather')).resolves.toBeNull();
    expect(console.warn).toHaveBeenCalledExactlyOnceWith('OpenAPI spec not available for API');
    expect(console.error).not.toHaveBeenCalled();
  });

  it.each([
    ['getCategories', 'categories'],
    ['getUniverses', 'universes'],
    ['getTags', 'tags'],
  ] as const)('%s returns no options and logs only a fixed warning', async (method, resource) => {
    vi.mocked(apiClient.get).mockRejectedValueOnce(httpError(500));

    await expect(apiCatalogService[method]()).resolves.toEqual([]);
    expect(apiClient.get).toHaveBeenCalledWith(`/v1/portal/api-${resource}`);
    expect(console.warn).toHaveBeenCalledExactlyOnceWith(`Failed to fetch ${resource}`);
    expect(console.error).not.toHaveBeenCalled();
  });
});
