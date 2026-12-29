import { apiCatalogService } from './apiCatalog';
import { mcpServersService } from './mcpServers';
import type {
  API,
  MCPServer,
  MarketplaceItem,
  MarketplaceCategory,
  MarketplaceFilters,
  MarketplaceStats,
} from '../types';

const MAX_CATALOG_PAGES = 50;

function apiToMarketplaceItem(api: API): MarketplaceItem {
  return {
    id: `api-${api.id}`,
    type: 'api',
    name: api.name,
    displayName: api.displayName || api.name,
    description: api.description || '',
    category: api.category || 'uncategorized',
    tags: api.tags || [],
    status: api.status,
    version: api.version,
    createdAt: api.createdAt,
    updatedAt: api.updatedAt,
    api,
  };
}

function mcpServerToMarketplaceItem(server: MCPServer): MarketplaceItem {
  return {
    id: `mcp-${server.id}`,
    type: 'mcp-server',
    name: server.name,
    displayName: server.displayName || server.name,
    description: server.description || '',
    category: server.category || 'uncategorized',
    tags: server.tools?.map((t) => t.name).slice(0, 5) || [],
    status: server.status,
    version: server.version,
    createdAt: server.created_at,
    updatedAt: server.updated_at,
    mcpServer: server,
  };
}

function applyFilters(items: MarketplaceItem[], filters: MarketplaceFilters): MarketplaceItem[] {
  let filtered = [...items];

  if (filters.search) {
    const q = filters.search.toLowerCase();
    filtered = filtered.filter(
      (item) =>
        item.name.toLowerCase().includes(q) ||
        item.displayName.toLowerCase().includes(q) ||
        item.description.toLowerCase().includes(q) ||
        item.tags.some((t) => t.toLowerCase().includes(q)) ||
        item.mcpServer?.tools?.some((tool) => tool.name.toLowerCase().includes(q))
    );
  }

  if (filters.type && filters.type !== 'all') {
    filtered = filtered.filter((item) => item.type === filters.type);
  }

  if (filters.category) {
    filtered = filtered.filter((item) => item.category === filters.category);
  }

  if (filters.audience) {
    filtered = filtered.filter((item) => item.api?.audience === filters.audience);
  }

  if (filters.status) {
    filtered = filtered.filter((item) => item.status === filters.status);
  }

  if (filters.tags && filters.tags.length > 0) {
    filtered = filtered.filter((item) => filters.tags!.some((tag) => item.tags.includes(tag)));
  }

  if (filters.authType) {
    const authTagMap: Record<string, string[]> = {
      oauth2: ['oauth2', 'oidc'],
      api_key: ['api-key', 'apikey'],
      mtls: ['mtls', 'mutual-tls'],
      basic: ['basic', 'basic-auth'],
    };
    const matchTags = authTagMap[filters.authType] || [filters.authType];
    filtered = filtered.filter((item) => {
      const lowerTags = item.tags.map((t) => t.toLowerCase());
      return matchTags.some((mt) => lowerTags.includes(mt));
    });
  }

  return filtered;
}

function extractCategories(items: MarketplaceItem[]): MarketplaceCategory[] {
  const categoryMap = new Map<string, number>();
  for (const item of items) {
    const cat = item.category || 'uncategorized';
    categoryMap.set(cat, (categoryMap.get(cat) || 0) + 1);
  }
  return Array.from(categoryMap.entries())
    .map(([name, count]) => ({ id: name, name, count }))
    .sort((a, b) => b.count - a.count);
}

function logMarketplaceError(context: string, error: unknown): void {
  const status =
    typeof error === 'object' && error !== null
      ? ((error as { response?: { status?: unknown }; status?: unknown }).response?.status ??
        (error as { status?: unknown }).status)
      : undefined;
  if (typeof status === 'number') {
    console.error(context, status);
  } else {
    console.error(context);
  }
}

/** Undated items sort last. */
const time = (date?: string) => (date ? new Date(date).getTime() : 0);

export const marketplaceService = {
  getItems: async (
    filters?: MarketplaceFilters
  ): Promise<{ items: MarketplaceItem[]; total: number; stats: MarketplaceStats }> => {
    try {
      const catalogPageSize = 100;
      const universe = filters?.universe || undefined;
      const [apisResult, servers] = await Promise.all([
        apiCatalogService.listAPIs({ page: 1, pageSize: catalogPageSize, universe }),
        mcpServersService.getServers(),
      ]);

      const apiItems = apisResult.items.map(apiToMarketplaceItem);
      const lastPage =
        apiItems.length === 0 ? 1 : Math.min(apisResult.totalPages, MAX_CATALOG_PAGES);
      for (let page = 2; page <= lastPage; page++) {
        const result = await apiCatalogService.listAPIs({
          page,
          pageSize: catalogPageSize,
          universe,
        });
        if (result.items.length === 0) break;
        apiItems.push(...result.items.map(apiToMarketplaceItem));
      }

      const serverItems = servers.map(mcpServerToMarketplaceItem);
      const allItems = [...apiItems, ...serverItems];

      const categories = extractCategories(allItems);
      const stats: MarketplaceStats = {
        totalAPIs: apiItems.length,
        totalMCPServers: serverItems.length,
        totalItems: allItems.length,
        categories,
      };

      const filtered = filters ? applyFilters(allItems, filters) : allItems;

      // Sort (CAB-1906) — sorts in-place on the filtered copy
      if (filters?.sortBy === 'updated_at') {
        filtered.sort((a, b) => time(b.updatedAt) - time(a.updatedAt));
      } else if (filters?.sortBy === 'created_at') {
        filtered.sort((a, b) => time(b.createdAt) - time(a.createdAt));
      } else {
        filtered.sort((a, b) => a.displayName.localeCompare(b.displayName));
      }

      // Client-side pagination
      const page = filters?.page || 1;
      const pageSize = filters?.pageSize || 20;
      const start = (page - 1) * pageSize;
      const paginated = filtered.slice(start, start + pageSize);

      return { items: paginated, total: filtered.length, stats };
    } catch (error) {
      logMarketplaceError('Failed to fetch marketplace items', error);
      throw error;
    }
  },

  getFeaturedItems: async (): Promise<MarketplaceItem[]> => {
    try {
      const [apisResult, servers] = await Promise.all([
        apiCatalogService.listAPIs({ page: 1, pageSize: 6 }),
        mcpServersService.getServers(),
      ]);

      const apiItems = apisResult.items.slice(0, 3).map((api) => ({
        ...apiToMarketplaceItem(api),
        featured: true,
      }));
      const serverItems = servers.slice(0, 3).map((server) => ({
        ...mcpServerToMarketplaceItem(server),
        featured: true,
      }));

      return [...apiItems, ...serverItems];
    } catch (error) {
      logMarketplaceError('Failed to fetch featured items', error);
      return [];
    }
  },
};
