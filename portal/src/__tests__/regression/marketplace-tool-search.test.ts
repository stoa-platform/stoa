// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { marketplaceService } from '../../services/marketplace';

describe('regression/marketplace tool search', () => {
  const previewTags = ['ListOrders', 'GetOrder', 'ListProducts', 'GetProduct', 'GetCustomer'];
  const tools = [...previewTags, 'FindInvoice'].map((name) => ({ name }));
  const server = setupServer(
    http.get('*/v1/portal/apis', () =>
      HttpResponse.json({ apis: [], total: 0, page: 1, page_size: 100 })
    ),
    http.get('*/v1/mcp/servers', () =>
      HttpResponse.json({ servers: [{ id: '1', name: 'Store', tools }], total_count: 1 })
    )
  );

  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('finds a server by its sixth tool and keeps the first five tags', async () => {
    const { items } = await marketplaceService.getItems({ search: 'invoice' });

    expect(items).toMatchObject([{ type: 'mcp-server', name: 'Store', tags: previewTags }]);
  });
});
