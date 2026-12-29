// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { Route, Routes } from 'react-router-dom';
import { afterAll, beforeAll, describe, expect, it, vi } from 'vitest';
import { APICard } from '../../components/apis/APICard';
import { APIDetail } from '../../pages/apis/APIDetail';
import { APITestingSandbox } from '../../pages/apis/APITestingSandbox';
import { apiCatalogService } from '../../services/apiCatalog';
import { marketplaceService } from '../../services/marketplace';
import {
  createAuthMock,
  createPortalEnvironmentMock,
  renderWithProviders,
} from '../../test/helpers';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => createAuthMock('viewer') }));
vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => createPortalEnvironmentMock(),
}));

// What the control plane sends: neither dates nor an endpoint list
const payload = { id: 'orders', name: 'orders', version: '1.0.0', status: 'published' };
const dated = { ...payload, id: 'dated', updated_at: '2026-02-03T12:00:00Z', endpoint_count: 0 };
const server = setupServer(
  http.get('*/v1/portal/apis', () => HttpResponse.json({ apis: [payload, dated], total: 2 })),
  http.get('*/v1/portal/apis/orders', () => HttpResponse.json(payload)),
  http.get('*/v1/portal/apis/orders/openapi', () => HttpResponse.json({})),
  http.get('*/v1/mcp/servers', () => HttpResponse.json({ servers: [], total_count: 0 })),
  http.all('*', () => new HttpResponse(null, { status: 404 }))
);
const renderAt = (element: JSX.Element) =>
  renderWithProviders(
    <Routes>
      <Route path="/apis/:id" element={element} />
    </Routes>,
    { route: '/apis/orders' }
  );

describe('regression/api metadata', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());

  it('does not invent dates or endpoint counts', async () => {
    const { items } = await apiCatalogService.listAPIs();

    expect(items[0].updatedAt).toBeUndefined();
    expect(items[0].createdAt).toBeUndefined();
    expect(items[0].endpointCount).toBeUndefined();
    expect(items[1]).toMatchObject({ updatedAt: dated.updated_at, endpointCount: 0 });
  });

  it('shows a dash on the card of an API without a date', async () => {
    const { items } = await apiCatalogService.listAPIs();
    renderWithProviders(
      <>
        <APICard api={items[0]} />
        <APICard api={items[1]} />
      </>
    );

    expect(screen.getByText('—')).toBeInTheDocument();
    expect(screen.getByText('Feb 3, 2026')).toBeInTheDocument();
  });

  it('shows dashes in the detail page and the sandbox', async () => {
    const detail = renderAt(<APIDetail />);
    expect(await screen.findByText('Updated —')).toBeInTheDocument();
    detail.unmount();

    renderAt(<APITestingSandbox />);
    const label = await screen.findByText('Endpoints', { selector: 'dt' });
    expect(label.nextElementSibling).toHaveTextContent('—');
  });

  it('sorts undated APIs last', async () => {
    const { items } = await marketplaceService.getItems({ sortBy: 'updated_at' });
    expect(items.map((item) => item.api?.id)).toEqual(['dated', 'orders']);
  });
});
