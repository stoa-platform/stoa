/**
 * AI Tools Page
 *
 * Browse AI Tools (grouped tool collections) with role-based visibility.
 * - Platform tools (admin-only) shown only to cpi-admin/tenant-admin/devops
 * - Tenant tools visible to all tenant members
 * - Public tools visible to all authenticated users
 */

import { useState, useEffect, useMemo } from 'react';
import { Link } from 'react-router-dom';
import {
  Search,
  Server,
  Settings,
  Users,
  Globe,
  ArrowRight,
  Wrench,
  AlertCircle,
  RefreshCw,
  Shield,
  CheckCircle,
  Clock,
} from 'lucide-react';
import { useAuth } from '../../contexts/AuthContext';
import { LoadError } from '../../components/common/LoadError';
import { mcpServersService } from '../../services/mcpServers';
import { ServerCardSkeletonGrid } from '../../components/skeletons';
import type { MCPServer, MCPServerSubscription } from '../../types';

type ServerCategory = 'all' | 'platform' | 'tenant' | 'public';

const categoryConfig: Record<
  ServerCategory,
  {
    label: string;
    icon: React.ElementType;
    description: string;
  }
> = {
  all: { label: 'All Tools', icon: Server, description: 'All available AI tools' },
  platform: { label: 'Platform Tools', icon: Settings, description: 'STOA administration tools' },
  tenant: { label: 'Tenant Tools', icon: Users, description: 'Organization-specific tools' },
  public: { label: 'Public Tools', icon: Globe, description: 'Publicly available tools' },
};

const statusColors: Record<string, { bg: string; text: string }> = {
  active: { bg: 'bg-green-100 dark:bg-green-900/30', text: 'text-green-700 dark:text-green-400' },
  maintenance: {
    bg: 'bg-amber-100 dark:bg-amber-900/30',
    text: 'text-amber-700 dark:text-amber-400',
  },
  deprecated: { bg: 'bg-red-100 dark:bg-red-900/30', text: 'text-red-700 dark:text-red-400' },
};

const subscriptionLabels = new Map<MCPServerSubscription['status'], string>([
  ['active', 'Subscribed'],
  ['pending', 'Pending'],
  ['suspended', 'Suspended'],
  ['revoked', 'Revoked'],
]);

export function MCPServersPage() {
  const { user, isAuthenticated, accessToken } = useAuth();
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState<ServerCategory>('all');
  const [servers, setServers] = useState<MCPServer[]>([]);
  const [subscriptions, setSubscriptions] = useState<MCPServerSubscription[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [subscriptionsFailed, setSubscriptionsFailed] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);

  // Check if user has admin/devops role
  const isAdminUser = useMemo(() => {
    const roles = user?.roles || [];
    return (
      roles.includes('cpi-admin') || roles.includes('tenant-admin') || roles.includes('devops')
    );
  }, [user?.roles]);

  // Load servers
  useEffect(() => {
    if (!isAuthenticated || !accessToken) return;

    async function loadServers() {
      setIsLoading(true);
      setError(null);

      try {
        const fetchedServers = await mcpServersService.getVisibleServers(user);
        setServers(fetchedServers);

        // Try to fetch subscriptions (non-blocking)
        try {
          const subs = await mcpServersService.getMyServerSubscriptions();
          setSubscriptions(subs);
          setSubscriptionsFailed(false);
        } catch {
          setSubscriptionsFailed(true);
          setSubscriptions([]);
        }
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load servers');
      } finally {
        setIsLoading(false);
      }
    }

    loadServers();
  }, [isAuthenticated, accessToken, user, refreshKey]);

  // Filter servers by category and search
  const filteredServers = useMemo(() => {
    let result = servers;

    // Filter by category
    if (selectedCategory !== 'all') {
      result = result.filter((s) => s.category === selectedCategory);
    }

    // Filter by search
    if (searchQuery.trim()) {
      const query = searchQuery.toLowerCase();
      result = result.filter(
        (s) =>
          s.displayName.toLowerCase().includes(query) ||
          s.description.toLowerCase().includes(query) ||
          s.tools.some((t) => t.displayName.toLowerCase().includes(query))
      );
    }

    return result;
  }, [servers, selectedCategory, searchQuery]);

  // Get subscription status for a server
  const getSubscriptionStatus = (serverId: string) => {
    return subscriptions.find((s) => s.server_id === serverId);
  };

  // Available categories based on user's roles
  const availableCategories = useMemo(() => {
    const cats: ServerCategory[] = ['all'];
    if (isAdminUser) cats.push('platform');
    cats.push('tenant', 'public');
    return cats;
  }, [isAdminUser]);

  // Get category icon
  const getCategoryIcon = (category: string) => {
    switch (category) {
      case 'platform':
        return Settings;
      case 'tenant':
        return Users;
      case 'public':
        return Globe;
      default:
        return Server;
    }
  };

  const handleRefresh = () => {
    setRefreshKey((k) => k + 1);
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">AI Tools</h1>
          <p className="text-neutral-500 dark:text-neutral-400 mt-1">
            Discover and subscribe to AI-powered tool collections
          </p>
        </div>
        <button
          onClick={handleRefresh}
          disabled={isLoading}
          className="inline-flex items-center gap-2 px-4 py-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-200 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-700 transition-colors disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${isLoading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      {/* Admin Notice */}
      {isAdminUser && (
        <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-4">
          <div className="flex items-start gap-3">
            <Shield className="h-5 w-5 text-blue-600 dark:text-blue-400 mt-0.5" />
            <div>
              <h3 className="font-medium text-blue-800 dark:text-blue-300">Admin Access</h3>
              <p className="text-sm text-blue-600 dark:text-blue-400 mt-1">
                You have access to Platform Tools (STOA administration) which are not visible to
                standard users.
              </p>
            </div>
          </div>
        </div>
      )}

      {/* Search and Category Filter */}
      <div className="flex flex-col sm:flex-row gap-4">
        <div className="relative flex-1">
          <Search className="absolute left-3 top-1/2 -translate-y-1/2 h-5 w-5 text-muted" />
          <input
            aria-label="Search AI tools..."
            type="text"
            placeholder="Search AI tools..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-10 pr-4 py-2 border border-neutral-300 dark:border-neutral-600 bg-white dark:bg-neutral-800 text-neutral-900 dark:text-white placeholder-neutral-500 dark:placeholder-neutral-400 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
          />
        </div>
      </div>

      {/* Category Tabs */}
      <div className="flex flex-wrap gap-2 border-b border-neutral-200 dark:border-neutral-700 pb-4">
        {availableCategories.map((cat) => {
          const config = categoryConfig[cat];
          const Icon = config.icon;
          const count =
            cat === 'all' ? servers.length : servers.filter((s) => s.category === cat).length;

          return (
            <button
              key={cat}
              aria-pressed={selectedCategory === cat}
              onClick={() => setSelectedCategory(cat)}
              className={`inline-flex items-center gap-2 px-4 py-2 rounded-lg text-sm font-medium transition-colors ${
                selectedCategory === cat
                  ? 'bg-primary-100 dark:bg-primary-900/30 text-primary-700 dark:text-primary-300 border border-primary-200 dark:border-primary-700'
                  : 'bg-neutral-50 dark:bg-neutral-800 text-neutral-600 dark:text-neutral-300 border border-neutral-200 dark:border-neutral-700 hover:bg-neutral-100 dark:hover:bg-neutral-700'
              }`}
            >
              <Icon className="h-4 w-4" />
              {config.label}
              <span
                className={`px-2 py-0.5 rounded-full text-xs ${
                  selectedCategory === cat
                    ? 'bg-primary-200 dark:bg-primary-800'
                    : 'bg-neutral-200 dark:bg-neutral-700'
                }`}
              >
                {count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Loading State */}
      {isLoading && <ServerCardSkeletonGrid count={6} />}

      {/* Error State */}
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-6">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 text-red-500 dark:text-red-400 mt-0.5" />
            <div>
              <h3 className="font-medium text-red-800 dark:text-red-300">Failed to load servers</h3>
              <p className="text-sm text-red-600 dark:text-red-400 mt-1">{error}</p>
              <button
                onClick={handleRefresh}
                className="mt-3 px-4 py-2 bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-300 rounded-lg hover:bg-red-200 dark:hover:bg-red-900/50 text-sm font-medium transition-colors"
              >
                Try Again
              </button>
            </div>
          </div>
        </div>
      )}

      {!isLoading && !error && subscriptionsFailed && (
        <LoadError message="Could not load your subscription status." onRetry={handleRefresh} />
      )}

      {/* Servers Grid */}
      {!isLoading && !error && filteredServers.length > 0 && (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {filteredServers.map((server) => {
            const CategoryIcon = getCategoryIcon(server.category);
            const statusStyle = statusColors[server.status] || statusColors.active;
            const subscription = getSubscriptionStatus(server.id);

            return (
              <Link
                key={server.id}
                to={`/servers/${server.id}`}
                className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-5 hover:border-primary-300 dark:hover:border-primary-600 hover:shadow-md transition-all group"
              >
                {/* Header */}
                <div className="flex items-start justify-between mb-3">
                  <div className="p-2 bg-primary-50 rounded-lg">
                    <CategoryIcon className="h-5 w-5 text-primary-600" />
                  </div>
                  <div className="flex items-center gap-2">
                    {subscription && (
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-1 text-xs font-medium rounded ${
                          subscription.status === 'active'
                            ? 'bg-green-100 text-green-700'
                            : 'bg-amber-100 text-amber-700'
                        }`}
                      >
                        {subscription.status === 'active' && <CheckCircle className="h-3 w-3" />}
                        {subscription.status === 'pending' && <Clock className="h-3 w-3" />}
                        {subscriptionLabels.get(subscription.status) ?? 'Unknown'}
                      </span>
                    )}
                    <span
                      className={`px-2 py-1 text-xs font-medium rounded ${statusStyle.bg} ${statusStyle.text}`}
                    >
                      {server.status}
                    </span>
                  </div>
                </div>

                {/* Title & Description */}
                <h3 className="font-semibold text-neutral-900 dark:text-white group-hover:text-primary-700 dark:group-hover:text-primary-400 transition-colors">
                  {server.displayName}
                </h3>
                <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1 line-clamp-2">
                  {server.description}
                </p>

                {/* Tools Count */}
                <div className="flex items-center gap-4 mt-4 text-sm text-neutral-500 dark:text-neutral-400">
                  <div className="flex items-center gap-1">
                    <Wrench className="h-4 w-4" />
                    <span>{server.tools.length} tools</span>
                  </div>
                  {server.version && <span className="text-muted">v{server.version}</span>}
                </div>

                {/* Tools Preview */}
                <div className="flex flex-wrap gap-1 mt-3">
                  {server.tools.slice(0, 3).map((tool) => (
                    <span
                      key={tool.id}
                      className="inline-flex items-center px-2 py-0.5 text-xs bg-neutral-100 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300 rounded-full"
                    >
                      {tool.displayName}
                    </span>
                  ))}
                  {server.tools.length > 3 && (
                    <span className="text-xs text-muted">+{server.tools.length - 3} more</span>
                  )}
                </div>

                {/* Footer */}
                <div className="flex items-center justify-between mt-4 pt-4 border-t border-neutral-100 dark:border-neutral-700">
                  <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 bg-neutral-100 dark:bg-neutral-700 px-2 py-1 rounded capitalize">
                    {server.category}
                  </span>
                  <span className="flex items-center gap-1 text-sm font-medium text-primary-600 group-hover:text-primary-700">
                    {subscription ? 'Manage' : 'Subscribe'}
                    <ArrowRight className="h-4 w-4" />
                  </span>
                </div>
              </Link>
            );
          })}
        </div>
      )}

      {/* Empty State */}
      {!isLoading && !error && filteredServers.length === 0 && (
        <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-12 text-center">
          <div className="inline-flex p-4 bg-neutral-100 dark:bg-neutral-700 rounded-full mb-4">
            <Wrench className="h-8 w-8 text-muted" />
          </div>
          <h2 className="text-xl font-semibold text-neutral-900 dark:text-white mb-2">
            No AI Tools Found
          </h2>
          <p className="text-neutral-500 dark:text-neutral-400 max-w-md mx-auto mb-6">
            {searchQuery || selectedCategory !== 'all'
              ? 'No tools match your current filters. Try adjusting your search or category.'
              : 'No AI tools are currently available for your account.'}
          </p>
          {(searchQuery || selectedCategory !== 'all') && (
            <button
              onClick={() => {
                setSearchQuery('');
                setSelectedCategory('all');
              }}
              className="text-primary-600 hover:text-primary-700 font-medium"
            >
              Clear Filters
            </button>
          )}
        </div>
      )}
    </div>
  );
}

export default MCPServersPage;
