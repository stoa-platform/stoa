// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { marketplaceService } from '../../services/marketplace';

describe('regression/marketplace-audience', () => {
  const apis = [
    { id: '1', name: 'Accounts', audience: 'public' },
    { id: '2', name: 'Billing', audience: 'internal' },
  ];
  const catalog = { apis, total: 2, page: 1, page_size: 100 };
  const server = setupServer(
    http.get('*/v1/portal/apis', () => HttpResponse.json(catalog)),
    http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [], total_count: 0 }))
  );
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('filters by audience before pagination', async () => {
    const result = await marketplaceService.getItems({ audience: 'internal', pageSize: 1 });
    expect(result).toMatchObject({ total: 1, items: [{ name: 'Billing' }] });
  });
});
