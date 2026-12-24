import { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Wrench, AlertCircle, RefreshCw, Clock, Activity, Trash2 } from 'lucide-react';
import { mcpGatewayService } from '../../services/mcpGatewayApi';
import { EmptyState } from '@stoa/shared/components/EmptyState';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import type { Schemas } from '@stoa/shared/api-types';

type Subscription = Schemas['MCPSubscriptionResponse'];

const CANCELLABLE = ['active', 'pending'];

export function MySubscriptions() {
  const navigate = useNavigate();

  // State
  const [subscriptions, setSubscriptions] = useState<Subscription[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [unsubscribing, setUnsubscribing] = useState<string | null>(null);

  // Load data
  useEffect(() => {
    async function loadSubscriptions() {
      try {
        setLoading(true);
        setError(null);

        setSubscriptions(await mcpGatewayService.getMySubscriptions());
      } catch {
        console.error('Failed to load subscriptions');
        setError('Failed to load subscriptions');
        setLoadFailed(true);
      } finally {
        setLoading(false);
      }
    }

    loadSubscriptions();
  }, []);

  // Handlers
  const handleUnsubscribe = async (subscription: Subscription) => {
    try {
      setUnsubscribing(subscription.id);
      setError(null);
      await mcpGatewayService.unsubscribeTool(subscription.id);
      // The API keeps a cancelled subscription, as revoked
      setSubscriptions((prev) =>
        prev.map((s) => (s.id === subscription.id ? { ...s, status: 'revoked' as const } : s))
      );
    } catch {
      console.error('Failed to unsubscribe');
      setError('Failed to cancel the subscription');
    } finally {
      setUnsubscribing(null);
    }
  };

  const statusColors: Record<string, string> = {
    active: 'bg-green-100 text-green-800 dark:bg-green-900/30 dark:text-green-400',
    suspended: 'bg-yellow-100 text-yellow-800 dark:bg-yellow-900/30 dark:text-yellow-400',
    revoked: 'bg-red-100 text-red-800 dark:bg-red-900/30 dark:text-red-400',
    expired: 'bg-neutral-100 text-neutral-800 dark:bg-neutral-700 dark:text-neutral-300',
    pending: 'bg-neutral-100 text-neutral-800 dark:bg-neutral-700 dark:text-neutral-300',
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="flex items-center justify-between">
          <div className="h-8 w-48 bg-neutral-200 rounded animate-pulse" />
          <div className="h-10 w-32 bg-neutral-200 rounded animate-pulse" />
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">My Subscriptions</h1>
          <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
            Manage your MCP server subscriptions
          </p>
        </div>
        <Link
          to="/ai-tools"
          className="flex items-center gap-2 px-4 py-2 bg-blue-600 text-white rounded-lg text-sm hover:bg-blue-700 transition-colors"
        >
          <Wrench className="h-4 w-4" />
          Browse Catalog
        </Link>
      </div>

      {/* Error */}
      {error && (
        <div
          role="alert"
          className="flex items-center gap-2 p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-red-700 dark:text-red-400"
        >
          <AlertCircle className="h-5 w-5 flex-shrink-0" />
          <span className="text-sm">{error}</span>
        </div>
      )}

      {/* Subscriptions List */}
      {subscriptions.length > 0 ? (
        <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 overflow-hidden">
          <table className="w-full">
            <thead className="bg-neutral-50 dark:bg-neutral-700 border-b border-neutral-200 dark:border-neutral-600">
              <tr>
                <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                  Server
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                  Status
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                  Usage
                </th>
                <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                  Subscribed
                </th>
                <th className="px-6 py-3 text-right text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                  Actions
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-neutral-200 dark:divide-neutral-700">
              {subscriptions.map((sub) => {
                const name = sub.server?.display_name ?? sub.server_id;
                return (
                  <tr key={sub.id} className="hover:bg-neutral-50 dark:hover:bg-neutral-700">
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-3">
                        <div className="p-2 bg-blue-50 dark:bg-blue-900/30 rounded-lg">
                          <Wrench className="h-5 w-5 text-blue-600" />
                        </div>
                        <div>
                          <p className="font-medium text-neutral-900 dark:text-white">{name}</p>
                          {sub.server?.description && (
                            <p className="text-sm text-neutral-500 dark:text-neutral-400 line-clamp-1 max-w-xs">
                              {sub.server.description}
                            </p>
                          )}
                        </div>
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      <span
                        className={`px-2 py-1 rounded-full text-xs font-medium ${statusColors[sub.status]}`}
                      >
                        {sub.status}
                      </span>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-2 text-sm text-neutral-600 dark:text-neutral-300">
                        <Activity className="h-4 w-4 text-muted" />
                        <span>{sub.usage_count ?? 0} calls</span>
                      </div>
                    </td>
                    <td className="px-6 py-4">
                      <div className="flex items-center gap-2 text-sm text-neutral-500 dark:text-neutral-400">
                        <Clock className="h-4 w-4" />
                        {new Date(sub.created_at).toLocaleDateString()}
                      </div>
                    </td>
                    <td className="px-6 py-4 text-right">
                      {CANCELLABLE.includes(sub.status) && (
                        <button
                          onClick={() => handleUnsubscribe(sub)}
                          disabled={unsubscribing === sub.id}
                          className="p-2 text-red-400 hover:text-red-600 transition-colors disabled:opacity-50"
                          title="Unsubscribe"
                          aria-label={`Unsubscribe from ${name}`}
                        >
                          {unsubscribing === sub.id ? (
                            <RefreshCw className="h-4 w-4 animate-spin" />
                          ) : (
                            <Trash2 className="h-4 w-4" />
                          )}
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : loadFailed ? null : (
        <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700">
          <EmptyState
            variant="subscriptions"
            title="No subscriptions yet"
            description="Servers you subscribe to appear here."
            action={{ label: 'Browse Tool Catalog', onClick: () => navigate('/ai-tools') }}
          />
        </div>
      )}

      {/* Help Section */}
      {subscriptions.length > 0 && (
        <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-4">
          <h4 className="font-medium text-blue-900 dark:text-blue-400 mb-2">
            Using Subscribed Servers
          </h4>
          <p className="text-sm text-blue-700 dark:text-blue-300">
            Configure your MCP client (Claude Desktop, Cursor, etc.) to connect to the STOA MCP
            Gateway to use the tools of your subscribed servers. Visit any tool's "Quick Start" tab
            for setup instructions.
          </p>
        </div>
      )}
    </div>
  );
}
