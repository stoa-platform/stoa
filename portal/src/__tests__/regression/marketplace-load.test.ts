// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { marketplaceService } from '../../services/marketplace';

const apisUrl = '*/v1/portal/apis';
const serversUrl = '*/v1/mcp/servers';
const server = setupServer(
  http.get(apisUrl, () => HttpResponse.json({ apis: [], total: 0, page: 1, page_size: 100 })),
  http.get(serversUrl, () => HttpResponse.json({ servers: [], total_count: 0 }))
);

describe('regression/marketplace load', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('includes APIs beyond the first catalog page', async () => {
    const apis = Array.from({ length: 101 }, (_, i) => ({
      id: String(i + 1),
      name: `API ${i + 1}`,
    }));
    server.use(
      http.get(apisUrl, ({ request }) => {
        const page = Number(new URL(request.url).searchParams.get('page'));
        return HttpResponse.json({
          apis: apis.slice((page - 1) * 100, page * 100),
          total: apis.length,
          page,
          page_size: 100,
        });
      })
    );

    const { items, stats } = await marketplaceService.getItems({ search: 'API 101' });
    expect(stats.totalAPIs).toBe(101);
    expect(items.map((item) => item.name)).toEqual(['API 101']);
  });

  it('includes MCP servers beyond the first page', async () => {
    const servers = Array.from({ length: 101 }, (_, i) => ({
      id: String(i + 1),
      name: `Server ${i + 1}`,
    }));
    const requests: number[][] = [];
    server.use(
      http.get(serversUrl, ({ request }) => {
        const params = new URL(request.url).searchParams;
        const page = Number(params.get('page') ?? 1);
        const size = Number(params.get('page_size') ?? 20);
        requests.push([page, size]);
        return HttpResponse.json({
          servers: servers.slice((page - 1) * size, page * size),
          total_count: servers.length,
        });
      })
    );

    const { items, stats } = await marketplaceService.getItems({ search: 'Server 101' });
    expect(stats.totalMCPServers).toBe(101);
    expect(items.map((item) => item.name)).toEqual(['Server 101']);
    expect(requests).toEqual([
      [1, 100],
      [2, 100],
    ]);
  });

  it.each([apisUrl, serversUrl])('rejects when %s returns HTTP 500', async (url) => {
    server.use(http.get(url, () => new HttpResponse(null, { status: 500 })));

    await expect(marketplaceService.getItems()).rejects.toMatchObject({
      response: { status: 500 },
    });
  });

  it('returns an empty catalog when both lists are empty', async () => {
    await expect(marketplaceService.getItems()).resolves.toEqual({
      items: [],
      total: 0,
      stats: { totalAPIs: 0, totalMCPServers: 0, totalItems: 0, categories: [] },
    });
  });
});
