import type { MarketplaceItem } from '../../../types';

export function makeItem(overrides: Partial<MarketplaceItem> = {}): MarketplaceItem {
  return {
    id: 'api-123',
    type: 'api',
    name: 'Test API',
    displayName: 'Test API Display',
    description: 'A test API description',
    category: 'payments',
    tags: ['rest', 'json'],
    status: 'published',
    version: '1.0.0',
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-02T00:00:00Z',
    ...overrides,
  };
}
