// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { marketplaceService } from '../../services/marketplace';

const server = setupServer(
  http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [], total_count: 0 }))
);

function trackCatalogPages(totalPages: number, emptyPage?: number) {
  const pages: number[] = [];
  server.use(
    http.get('*/v1/portal/apis', ({ request }) => {
      const params = new URL(request.url).searchParams;
      const page = Number(params.get('page'));
      const pageSize = Number(params.get('page_size'));
      pages.push(page);
      // Fail fast if the cap regresses instead of serving thousands of requests.
      if (page > 50) return new HttpResponse(null, { status: 500 });
      return HttpResponse.json({
        apis: page === emptyPage ? [] : [{ id: String(page), name: `API ${page}` }],
        total: totalPages * pageSize,
        page,
        page_size: pageSize,
      });
    })
  );
  return pages;
}

describe('regression/marketplace-pagination-cap', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('does not request a second page when the first is empty', async () => {
    const pages = trackCatalogPages(5, 1);
    const { items } = await marketplaceService.getItems();

    expect(pages).toEqual([1]);
    expect(items).toEqual([]);
  });

  it('stops at the first empty page and keeps the preceding APIs', async () => {
    const pages = trackCatalogPages(5, 3);
    const { items } = await marketplaceService.getItems();

    expect(pages).toEqual([1, 2, 3]);
    expect(items.map((item) => item.name)).toEqual(['API 1', 'API 2']);
  });

  it('requests at most 50 pages when the catalog reports 10,000 pages', async () => {
    const pages = trackCatalogPages(10_000);
    const { stats } = await marketplaceService.getItems();

    expect(pages).toEqual(Array.from({ length: 50 }, (_, i) => i + 1));
    expect(stats.totalAPIs).toBe(50);
  });
});
