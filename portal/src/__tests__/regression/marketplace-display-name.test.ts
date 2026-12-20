// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { marketplaceService } from '../../services/marketplace';

describe('regression/marketplace API display names', () => {
  const apis = [
    { id: '1', name: 'orders', display_name: 'Purchase History' },
    { id: '2', name: 'products', display_name: '' },
  ];
  const server = setupServer(
    http.get('*/v1/portal/apis', () =>
      HttpResponse.json({ apis, total: apis.length, page: 1, page_size: 100 })
    ),
    http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [], total_count: 0 }))
  );

  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('finds an API by its display name and preserves both names', async () => {
    const { items } = await marketplaceService.getItems({ search: 'history' });

    expect(items).toMatchObject([{ type: 'api', name: 'orders', displayName: 'Purchase History' }]);
  });

  it('falls back to the API name when the display name is empty', async () => {
    const { items } = await marketplaceService.getItems({ search: 'products' });

    expect(items).toMatchObject([{ name: 'products', displayName: 'products' }]);
  });
});
