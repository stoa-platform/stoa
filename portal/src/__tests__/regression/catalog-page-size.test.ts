// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { apiCatalogService } from '../../services/apiCatalog';
import { server } from '../../test/mocks/server';

describe('regression/catalog page size', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it.each([
    { source: 'server', requested: 20, returned: 10, pageSize: 10, totalPages: 5 },
    { source: 'requested', requested: 12, returned: undefined, pageSize: 12, totalPages: 4 },
    { source: 'default', requested: undefined, returned: undefined, pageSize: 20, totalPages: 3 },
  ])(
    'counts pages using the $source page size',
    async ({ requested, returned, pageSize, totalPages }) => {
      server.use(
        http.get('*/v1/portal/apis', () =>
          HttpResponse.json({ apis: [], total: 45, page: 1, page_size: returned })
        )
      );

      const page = await apiCatalogService.listAPIs({ pageSize: requested });

      expect(page).toMatchObject({ pageSize, totalPages });
    }
  );
});
