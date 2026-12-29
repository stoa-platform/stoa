import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
import { useState, useEffect, useCallback, useRef } from 'react';
import {
  Puzzle,
  RefreshCw,
  ExternalLink,
  CheckCircle,
  XCircle,
  Settings,
  X,
  KeyRound,
  ShieldCheck,
  ArrowUpRight,
} from 'lucide-react';
import { mcpConnectorsService } from '../../services/mcpConnectorsApi';
import { useAuth } from '../../contexts/AuthContext';
import { useToastActions } from '@stoa/shared/components/Toast';
import { useConfirm } from '@stoa/shared/components/ConfirmDialog';
import { EmptyState } from '@stoa/shared/components/EmptyState';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import type { ConnectorTemplate } from '../../types';
import { isHttpUrl } from '../../utils/navigation';

const categoryLabels: Record<string, string> = {
  'project-management': 'Project Management',
  development: 'Development',
  communication: 'Communication',
  monitoring: 'Monitoring',
  analytics: 'Analytics',
  security: 'Security',
  data: 'Data',
};

const transportLabels: Record<string, string> = {
  sse: 'SSE',
  streamable_http: 'Streamable HTTP',
  stdio: 'Stdio',
};

const oauthAppUrls: Record<string, string> = {
  linear: 'https://linear.app/settings/api/applications/new',
  github: 'https://github.com/settings/developers',
  notion: 'https://www.notion.so/my-integrations',
  slack: 'https://api.slack.com/apps',
  sentry: 'https://sentry.io/settings/developer-settings/',
};

const ALL_CATEGORY = '__all__';

const ENVIRONMENTS = ['dev', 'staging', 'production'] as const;
type Environment = (typeof ENVIRONMENTS)[number];

const environmentLabels: Record<Environment, string> = {
  dev: 'Development',
  staging: 'Staging',
  production: 'Production',
};

const HIGH_RISK_SLUGS = new Set(['stripe', 'cloudflare']);

export function ConnectorCatalog() {
  const { isReady } = useAuth();
  const toast = useToastActions();
  const [confirm, ConfirmDialog] = useConfirm();
  const mountedRef = useRef(true);

  const [connectors, setConnectors] = useState<ConnectorTemplate[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [categoryFilter, setCategoryFilter] = useState(ALL_CATEGORY);
  const [environmentFilter, setEnvironmentFilter] = useState<Environment | ''>('');
  const [connectingSlug, setConnectingSlug] = useState<string | null>(null);
  const [disconnectingSlug, setDisconnectingSlug] = useState<string | null>(null);
  const [promotingSlug, setPromotingSlug] = useState<string | null>(null);
  const [setupConnector, setSetupConnector] = useState<ConnectorTemplate | null>(null);

  const loadConnectors = useCallback(async () => {
    try {
      setLoading(true);
      const response = await mcpConnectorsService.listConnectors(
        undefined,
        environmentFilter || undefined
      );
      if (!mountedRef.current) return;
      setConnectors(response.connectors);
      setError(null);
    } catch (err: unknown) {
      if (!mountedRef.current) return;
      const message = err instanceof Error ? err.message : 'Failed to load connectors';
      setError(message);
    } finally {
      if (mountedRef.current) setLoading(false);
    }
  }, [environmentFilter]);

  useEffect(() => {
    mountedRef.current = true;
    if (isReady) {
      loadConnectors();
    }
    return () => {
      mountedRef.current = false;
    };
  }, [isReady, loadConnectors]);

  const handleConnect = useCallback(
    async (connector: ConnectorTemplate, clientId?: string, clientSecret?: string) => {
      try {
        setConnectingSlug(connector.slug);
        setSetupConnector(null);
        const response = await mcpConnectorsService.authorize(connector.slug, {
          redirect_after: window.location.href,
          client_id: clientId,
          client_secret: clientSecret,
        });
        window.location.href = response.authorize_url;
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Failed to start authorization';
        toast.error('Connection failed', message);
        setConnectingSlug(null);
      }
    },
    [toast]
  );

  const handleConnectClick = useCallback(
    (connector: ConnectorTemplate) => {
      if (connector.needs_setup) {
        setSetupConnector(connector);
      } else {
        handleConnect(connector);
      }
    },
    [handleConnect]
  );

  const handleDisconnect = useCallback(
    async (connector: ConnectorTemplate) => {
      const confirmed = await confirm({
        title: `Disconnect ${connector.display_name}?`,
        message:
          'This will remove the connected server and its tools. You can reconnect at any time.',
        confirmLabel: 'Disconnect',
        variant: 'danger',
      });
      if (!confirmed) return;

      try {
        setDisconnectingSlug(connector.slug);
        await mcpConnectorsService.disconnect(connector.slug);
        toast.success('Disconnected', `${connector.display_name} has been disconnected`);
        await loadConnectors();
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Failed to disconnect';
        toast.error('Disconnect failed', message);
      } finally {
        if (mountedRef.current) setDisconnectingSlug(null);
      }
    },
    [confirm, toast]
  );

  const handlePromote = useCallback(
    async (connector: ConnectorTemplate, targetEnvironment: string) => {
      const isHighRisk = HIGH_RISK_SLUGS.has(connector.slug);
      const isProduction = targetEnvironment === 'production';

      if (isHighRisk && isProduction) {
        const confirmed = await confirm({
          title: `Promote ${connector.display_name} to Production?`,
          message:
            'This is a high-risk connector. Promoting to production will clone credentials and make this connector available in the production environment.',
          confirmLabel: 'Promote to Production',
          variant: 'danger',
        });
        if (!confirmed) return;
      }

      try {
        setPromotingSlug(connector.slug);
        const result = await mcpConnectorsService.promote(connector.slug, {
          target_environment: targetEnvironment,
          confirm: isHighRisk && isProduction,
        });
        toast.success(
          'Promoted',
          `${connector.display_name} promoted from ${result.source_environment} to ${result.target_environment}`
        );
        await loadConnectors();
      } catch (err: unknown) {
        const message = err instanceof Error ? err.message : 'Failed to promote connector';
        toast.error('Promote failed', message);
      } finally {
        if (mountedRef.current) setPromotingSlug(null);
      }
    },
    [confirm, toast]
  );

  // Derive categories from data
  const categories = [
    ALL_CATEGORY,
    ...Array.from(new Set(connectors.map((c) => c.category))).sort(),
  ];

  const featured = connectors.filter((c) => c.is_featured);
  const filtered =
    categoryFilter === ALL_CATEGORY
      ? connectors
      : connectors.filter((c) => c.category === categoryFilter);

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="flex justify-between items-center">
          <div className="h-8 w-64 bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
          <div className="h-10 w-24 bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
        </div>
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {[1, 2, 3, 4, 5, 6].map((i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex justify-between items-center">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">MCP Connectors</h1>
          <p className="text-neutral-500 dark:text-neutral-400 mt-1">
            Connect third-party services to STOA with one click via OAuth
          </p>
        </div>
        <div className="flex items-center gap-3">
          <select
            aria-label="Environment"
            value={environmentFilter}
            onChange={(e) => setEnvironmentFilter(e.target.value as Environment | '')}
            className="px-3 py-2 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 text-neutral-700 dark:text-neutral-300"
          >
            <option value="">All environments</option>
            {ENVIRONMENTS.map((env) => (
              <option key={env} value={env}>
                {environmentLabels[env]}
              </option>
            ))}
          </select>
          <button
            onClick={loadConnectors}
            className="flex items-center gap-2 px-4 py-2 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-800 text-neutral-700 dark:text-neutral-300"
          >
            <RefreshCw className="h-4 w-4" />
            Refresh
          </button>
        </div>
      </div>

      {/* Error */}
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg">
          {error}
          <button onClick={() => setError(null)} className="float-right font-bold">
            &times;
          </button>
        </div>
      )}

      {/* Featured section */}
      {featured.length > 0 && categoryFilter === ALL_CATEGORY && (
        <div>
          <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-3">Featured</h2>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            {featured.map((connector) => (
              <ConnectorCard
                key={connector.id}
                connector={connector}
                onConnect={handleConnectClick}
                onDisconnect={handleDisconnect}
                onPromote={handlePromote}
                connectingSlug={connectingSlug}
                disconnectingSlug={disconnectingSlug}
                promotingSlug={promotingSlug}
                featured
              />
            ))}
          </div>
        </div>
      )}

      {/* Category filter tabs */}
      {categories.length > 2 && (
        <div className="flex gap-2 flex-wrap">
          {categories.map((cat) => (
            <button
              key={cat}
              onClick={() => setCategoryFilter(cat)}
              className={`px-3 py-1.5 text-sm rounded-full transition-colors ${
                categoryFilter === cat
                  ? 'bg-primary-600 text-white'
                  : 'bg-neutral-100 dark:bg-neutral-800 text-neutral-600 dark:text-neutral-300 hover:bg-neutral-200 dark:hover:bg-neutral-700'
              }`}
            >
              {cat === ALL_CATEGORY ? 'All' : categoryLabels[cat] || cat}
            </button>
          ))}
        </div>
      )}

      {/* Connector grid */}
      {filtered.length === 0 ? (
        <div className="bg-white dark:bg-neutral-800 rounded-lg shadow">
          <EmptyState
            variant="default"
            title="No connectors available"
            description="No connector templates match your filter. Try selecting a different category."
          />
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filtered.map((connector) => (
            <ConnectorCard
              key={connector.id}
              connector={connector}
              onConnect={handleConnectClick}
              onDisconnect={handleDisconnect}
              onPromote={handlePromote}
              connectingSlug={connectingSlug}
              disconnectingSlug={disconnectingSlug}
              promotingSlug={promotingSlug}
            />
          ))}
        </div>
      )}

      {/* Setup Dialog */}
      {setupConnector && (
        <SetupDialog
          connector={setupConnector}
          onClose={() => setSetupConnector(null)}
          onSubmit={(clientId, clientSecret) =>
            handleConnect(setupConnector, clientId, clientSecret)
          }
          isLoading={connectingSlug === setupConnector.slug}
        />
      )}

      {ConfirmDialog}
    </div>
  );
}

// ─── Setup Dialog ────────────────────────────────────────────────────────────

interface SetupDialogProps {
  connector: ConnectorTemplate;
  onClose: () => void;
  onSubmit: (clientId: string, clientSecret?: string) => void;
  isLoading: boolean;
}

function SetupDialog({ connector, onClose, onSubmit, isLoading }: SetupDialogProps) {
  const [clientId, setClientId] = useState('');
  const [clientSecret, setClientSecret] = useState('');

  const oauthUrl = oauthAppUrls[connector.slug];
  const needsSecret = !connector.oauth_pkce_required;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!clientId.trim()) return;
    onSubmit(clientId.trim(), clientSecret.trim() || undefined);
  };

  return (
    <Modal
      onClose={onClose}
      className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-sm"
    >
      <div className="bg-white dark:bg-neutral-800 rounded-xl shadow-2xl w-full max-w-lg overflow-hidden">
        {/* Header */}
        <div className="flex items-center justify-between px-6 py-4 border-b dark:border-neutral-700">
          <div className="flex items-center gap-3">
            {connector.icon_url ? (
              <img src={connector.icon_url} alt="" className="w-8 h-8 rounded" />
            ) : (
              <div className="w-8 h-8 bg-neutral-100 dark:bg-neutral-700 rounded flex items-center justify-center">
                <Puzzle className="h-4 w-4 text-neutral-500" />
              </div>
            )}
            <div>
              <ModalTitle
                as="h2"
                className="text-lg font-semibold text-neutral-900 dark:text-white"
              >
                Connect {connector.display_name}
              </ModalTitle>
              <p className="text-xs text-neutral-500 dark:text-neutral-400">
                Enter your OAuth app credentials to enable the connection
              </p>
            </div>
          </div>
          <button
            aria-label="Close dialog"
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-700 text-neutral-500"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        <form onSubmit={handleSubmit}>
          <div className="px-6 py-5 space-y-4">
            {/* Instructions */}
            <div className="bg-blue-50 dark:bg-blue-900/20 border border-blue-200 dark:border-blue-800 rounded-lg p-3">
              <div className="flex gap-2">
                <KeyRound className="h-4 w-4 text-blue-600 dark:text-blue-400 mt-0.5 flex-shrink-0" />
                <div className="text-sm text-blue-700 dark:text-blue-300">
                  <p className="font-medium mb-1">One-time setup</p>
                  <p>
                    Create an OAuth app on {connector.display_name}, then paste the credentials
                    below.
                    {connector.oauth_pkce_required && (
                      <span className="ml-1">
                        This provider uses PKCE — no client secret needed.
                      </span>
                    )}
                  </p>
                  {oauthUrl && (
                    <a
                      href={oauthUrl}
                      target="_blank"
                      rel="noopener noreferrer"
                      className="inline-flex items-center gap-1 mt-2 text-blue-600 dark:text-blue-400 hover:underline font-medium"
                    >
                      Create {connector.display_name} OAuth app
                      <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>
            </div>

            {/* Redirect URI hint */}
            <div className="text-xs text-neutral-500 dark:text-neutral-400 bg-neutral-50 dark:bg-neutral-900 rounded-lg p-3 font-mono">
              <span className="text-muted">Redirect URI: </span>
              {window.location.origin}/mcp-connectors/callback
            </div>

            {/* Client ID */}
            <div>
              <label
                htmlFor="client-id"
                className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1.5"
              >
                Client ID <span className="text-red-500">*</span>
              </label>
              <input
                id="client-id"
                type="text"
                value={clientId}
                onChange={(e) => setClientId(e.target.value)}
                placeholder="e.g. abc123def456"
                autoFocus
                className="w-full px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white placeholder-neutral-400 focus:ring-2 focus:ring-primary-500 focus:border-primary-500 text-sm"
              />
            </div>

            {/* Client Secret (only for non-PKCE) */}
            {needsSecret && (
              <div>
                <label
                  htmlFor="client-secret"
                  className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1.5"
                >
                  Client Secret
                </label>
                <input
                  id="client-secret"
                  type="password"
                  value={clientSecret}
                  onChange={(e) => setClientSecret(e.target.value)}
                  placeholder="Enter client secret"
                  className="w-full px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-900 text-neutral-900 dark:text-white placeholder-neutral-400 focus:ring-2 focus:ring-primary-500 focus:border-primary-500 text-sm"
                />
              </div>
            )}

            {/* Security note */}
            <div className="flex items-start gap-2 text-xs text-neutral-500 dark:text-neutral-400">
              <ShieldCheck className="h-3.5 w-3.5 mt-0.5 flex-shrink-0" />
              <span>
                Credentials are stored securely and only used to authorize the OAuth connection.
                {needsSecret && ' The client secret is encrypted in Vault.'}
              </span>
            </div>
          </div>

          {/* Footer */}
          <div className="flex justify-end gap-3 px-6 py-4 border-t dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900/50">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800 text-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!clientId.trim() || isLoading}
              className="px-4 py-2 text-sm bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed flex items-center gap-2"
            >
              {isLoading ? (
                <>
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  Connecting...
                </>
              ) : (
                <>
                  <Settings className="h-4 w-4" />
                  Connect
                </>
              )}
            </button>
          </div>
        </form>
      </div>
    </Modal>
  );
}

// ─── Connector Card ──────────────────────────────────────────────────────────

interface ConnectorCardProps {
  connector: ConnectorTemplate;
  onConnect: (connector: ConnectorTemplate) => void;
  onDisconnect: (connector: ConnectorTemplate) => void;
  onPromote: (connector: ConnectorTemplate, targetEnvironment: string) => void;
  connectingSlug: string | null;
  disconnectingSlug: string | null;
  promotingSlug: string | null;
  featured?: boolean;
}

function ConnectorCard({
  connector,
  onConnect,
  onDisconnect,
  onPromote,
  connectingSlug,
  disconnectingSlug,
  promotingSlug,
  featured,
}: ConnectorCardProps) {
  const isConnecting = connectingSlug === connector.slug;
  const isDisconnecting = disconnectingSlug === connector.slug;
  const isPromoting = promotingSlug === connector.slug;

  // Determine next promotion target
  const nextEnvironment = connector.connected_environment
    ? connector.connected_environment === 'dev'
      ? 'staging'
      : connector.connected_environment === 'staging'
        ? 'production'
        : null
    : null;

  return (
    <div
      className={`bg-white dark:bg-neutral-800 rounded-lg shadow p-6 hover:shadow-md transition-shadow ${
        featured ? 'ring-2 ring-primary-200 dark:ring-primary-800' : ''
      }`}
    >
      {/* Header */}
      <div className="flex items-start gap-3 mb-4">
        {connector.icon_url ? (
          <img src={connector.icon_url} alt="" className="w-10 h-10 rounded flex-shrink-0" />
        ) : (
          <div className="w-10 h-10 bg-neutral-100 dark:bg-neutral-700 rounded flex items-center justify-center flex-shrink-0">
            <Puzzle className="h-5 w-5 text-neutral-500 dark:text-neutral-400" />
          </div>
        )}
        <div className="flex-1 min-w-0">
          <h3 className="text-lg font-semibold text-neutral-900 dark:text-white truncate">
            {connector.display_name}
          </h3>
          {connector.description && (
            <p className="text-sm text-neutral-500 dark:text-neutral-400 line-clamp-2 mt-0.5">
              {connector.description}
            </p>
          )}
        </div>
      </div>

      {/* Badges */}
      <div className="flex flex-wrap gap-2 mb-4">
        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-neutral-100 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300">
          {categoryLabels[connector.category] || connector.category}
        </span>
        <span className="inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium bg-blue-50 dark:bg-blue-900/30 text-blue-700 dark:text-blue-300">
          {transportLabels[connector.transport] || connector.transport}
        </span>
        {connector.is_connected && (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-green-50 dark:bg-green-900/30 text-green-700 dark:text-green-300">
            <CheckCircle className="h-3 w-3" />
            Connected
          </span>
        )}
        {connector.connected_environment && (
          <span
            className={`inline-flex items-center px-2 py-0.5 rounded-full text-xs font-medium ${
              connector.connected_environment === 'production'
                ? 'bg-red-50 dark:bg-red-900/30 text-red-700 dark:text-red-300'
                : connector.connected_environment === 'staging'
                  ? 'bg-amber-50 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300'
                  : 'bg-indigo-50 dark:bg-indigo-900/30 text-indigo-700 dark:text-indigo-300'
            }`}
          >
            {environmentLabels[connector.connected_environment as Environment] ||
              connector.connected_environment}
          </span>
        )}
        {connector.needs_setup && !connector.is_connected && (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-xs font-medium bg-amber-50 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300">
            <Settings className="h-3 w-3" />
            Setup required
          </span>
        )}
      </div>

      {/* Actions */}
      <div className="flex gap-2 pt-4 border-t dark:border-neutral-700">
        {connector.is_connected ? (
          <>
            <button
              onClick={() => onDisconnect(connector)}
              disabled={isDisconnecting}
              className="flex-1 flex items-center justify-center gap-1.5 px-3 py-2 text-sm border border-red-200 dark:border-red-800 text-red-600 dark:text-red-400 rounded-lg hover:bg-red-50 dark:hover:bg-red-900/20 disabled:opacity-50"
            >
              <XCircle className="h-4 w-4" />
              {isDisconnecting ? 'Disconnecting...' : 'Disconnect'}
            </button>
            {nextEnvironment && (
              <button
                onClick={() => onPromote(connector, nextEnvironment)}
                disabled={isPromoting}
                className="flex items-center justify-center gap-1.5 px-3 py-2 text-sm border border-primary-300 dark:border-primary-700 text-primary-600 dark:text-primary-400 rounded-lg hover:bg-primary-50 dark:hover:bg-primary-900/20 disabled:opacity-50"
                title={`Promote to ${environmentLabels[nextEnvironment as Environment]}`}
              >
                <ArrowUpRight className="h-4 w-4" />
                {isPromoting ? '...' : environmentLabels[nextEnvironment as Environment]}
              </button>
            )}
            {isHttpUrl(connector.documentation_url) && (
              <a
                href={connector.documentation_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-center px-3 py-2 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-300"
              >
                <ExternalLink className="h-4 w-4" />
              </a>
            )}
          </>
        ) : (
          <>
            <button
              onClick={() => onConnect(connector)}
              disabled={isConnecting}
              className="flex-1 px-3 py-2 text-sm bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50"
            >
              {isConnecting
                ? 'Connecting...'
                : connector.needs_setup
                  ? 'Set up & Connect'
                  : 'Connect'}
            </button>
            {isHttpUrl(connector.documentation_url) && (
              <a
                href={connector.documentation_url}
                target="_blank"
                rel="noopener noreferrer"
                className="flex items-center justify-center px-3 py-2 text-sm border border-neutral-300 dark:border-neutral-600 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-700 text-neutral-700 dark:text-neutral-300"
              >
                <ExternalLink className="h-4 w-4" />
              </a>
            )}
          </>
        )}
      </div>
    </div>
  );
}
