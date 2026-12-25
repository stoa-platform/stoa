import { useState, useEffect, useCallback } from 'react';
import { useAuth } from '../../contexts/AuthContext';
import { apiService } from '../../services/api';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import type { GatewayMode } from '../../types';

interface ModeConfig {
  id: GatewayMode;
  name: string;
  description: string;
  icon: string;
  color: string;
  bgColor: string;
  borderColor: string;
}

const modeConfigs: ModeConfig[] = [
  {
    id: 'edge-mcp',
    name: 'Edge MCP',
    description: 'MCP protocol with SSE transport for AI-native API access',
    icon: 'M13 10V3L4 14h7v7l9-11h-7z',
    color: 'text-blue-600',
    bgColor: 'bg-blue-50 dark:bg-blue-950/30',
    borderColor: 'border-blue-200 dark:border-blue-800',
  },
  {
    id: 'sidecar',
    name: 'Sidecar runtime',
    description: 'Policy enforcement runtime for proven same-pod Kubernetes sidecars',
    icon: 'M9 12l2 2 4-4m5.618-4.016A11.955 11.955 0 0112 2.944a11.955 11.955 0 01-8.618 3.04A12.02 12.02 0 003 9c0 5.591 3.824 10.29 9 11.622 5.176-1.332 9-6.03 9-11.622 0-1.042-.133-2.052-.382-3.016z',
    color: 'text-emerald-600',
    bgColor: 'bg-emerald-50 dark:bg-emerald-950/30',
    borderColor: 'border-emerald-200 dark:border-emerald-800',
  },
  {
    id: 'proxy',
    name: 'Proxy',
    description: 'Inline request/response transformation with rate limiting',
    icon: 'M8 7h12m0 0l-4-4m4 4l-4 4m0 6H4m0 0l4 4m-4-4l4-4',
    color: 'text-purple-600',
    bgColor: 'bg-purple-50 dark:bg-purple-950/30',
    borderColor: 'border-purple-200 dark:border-purple-800',
  },
  {
    id: 'shadow',
    name: 'Shadow',
    description: 'Passive traffic capture and UAC contract auto-generation',
    icon: 'M15 12a3 3 0 11-6 0 3 3 0 016 0z M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z',
    color: 'text-orange-600',
    bgColor: 'bg-orange-50 dark:bg-orange-950/30',
    borderColor: 'border-orange-200 dark:border-orange-800',
  },
  {
    id: 'connect',
    name: 'STOA Link',
    description: 'Lightweight agent bridging third-party gateways to the Control Plane',
    icon: 'M13.828 10.172a4 4 0 00-5.656 0l-4 4a4 4 0 105.656 5.656l1.102-1.101m-.758-4.899a4 4 0 005.656 0l4-4a4 4 0 00-5.656-5.656l-1.1 1.1',
    color: 'text-teal-600',
    bgColor: 'bg-teal-50 dark:bg-teal-950/30',
    borderColor: 'border-teal-200 dark:border-teal-800',
  },
];

const NO_DATA = '—';

interface ModeStats {
  mode: string;
  total: number;
  online: number;
  offline: number;
  degraded: number;
}

export function GatewayModesDashboard() {
  const { isReady } = useAuth();
  const [stats, setStats] = useState<{ modes: ModeStats[]; total_gateways: number } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const loadStats = useCallback(async () => {
    try {
      setLoading(true);
      const data = await apiService.getGatewayModeStats();
      setStats(data);
      setError(null);
    } catch (err: unknown) {
      const axiosErr = err as { response?: { data?: { detail?: string } }; message?: string };
      setError(
        axiosErr.response?.data?.detail || axiosErr.message || 'Failed to load gateway mode stats'
      );
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (isReady) {
      loadStats();
    }
  }, [isReady, loadStats]);

  // null means unknown. A mode missing from a loaded answer has no instance.
  const getModeStat = (modeId: string): ModeStats | null => {
    if (!stats) return null;
    const found = stats.modes.find((m) => m.mode === modeId);
    return found || { mode: modeId, total: 0, online: 0, offline: 0, degraded: 0 };
  };

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="h-8 w-64 bg-neutral-200 dark:bg-neutral-700 rounded animate-pulse" />
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
          {[1, 2, 3, 4].map((i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">Gateway Modes</h1>
        <p className="text-neutral-500 dark:text-neutral-400 mt-1">
          STOA Gateway deployment modes across your infrastructure (ADR-024)
        </p>
      </div>
      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 px-4 py-3 rounded-lg flex items-center justify-between">
          <span className="text-sm text-red-700 dark:text-red-400">{error}</span>
          <button
            onClick={loadStats}
            className="ml-4 inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-medium text-red-700 dark:text-red-300 bg-white dark:bg-neutral-800 border border-red-300 dark:border-red-700 rounded-lg hover:bg-red-50 dark:hover:bg-red-900/30 transition-colors"
          >
            <svg className="w-3.5 h-3.5" fill="none" stroke="currentColor" viewBox="0 0 24 24">
              <path
                strokeLinecap="round"
                strokeLinejoin="round"
                strokeWidth={2}
                d="M4 4v5h.582m15.356 2A8.001 8.001 0 004.582 9m0 0H9m11 11v-5h-.581m0 0a8.003 8.003 0 01-15.357-2m15.357 2H15"
              />
            </svg>
            Retry
          </button>
        </div>
      )}
      <div className="bg-gradient-to-r from-indigo-500 to-purple-600 rounded-xl p-6 text-white">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-indigo-100 text-sm font-medium">Total STOA Gateways</p>
            <p className="text-4xl font-bold mt-1">{stats?.total_gateways ?? NO_DATA}</p>
          </div>
          <div className="text-right">
            <p className="text-indigo-100 text-sm">Unified Architecture</p>
            <p className="text-lg font-medium mt-1">5 Deployment Modes</p>
          </div>
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
        {modeConfigs.map((mode) => {
          const stat = getModeStat(mode.id);
          return (
            <div
              key={mode.id}
              className={`${mode.bgColor} ${mode.borderColor} border-2 rounded-xl overflow-hidden hover:shadow-lg transition-shadow`}
            >
              <div className="p-6">
                <div className="flex items-center gap-3 mb-4">
                  <div
                    className={`p-2 rounded-lg bg-white dark:bg-neutral-800 shadow-sm ${mode.color}`}
                  >
                    <svg className="w-6 h-6" fill="none" stroke="currentColor" viewBox="0 0 24 24">
                      <path
                        strokeLinecap="round"
                        strokeLinejoin="round"
                        strokeWidth={2}
                        d={mode.icon}
                      />
                    </svg>
                  </div>
                  <h3 className="text-lg font-semibold text-neutral-900 dark:text-white">
                    {mode.name}
                  </h3>
                </div>
                <p className="text-sm text-neutral-600 dark:text-neutral-400 mb-4 min-h-[40px]">
                  {mode.description}
                </p>
                <div className="space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="text-2xl font-bold text-neutral-900 dark:text-white">
                      {stat?.total ?? NO_DATA}
                    </span>
                    <span className="text-sm text-neutral-500 dark:text-neutral-400">
                      instances
                    </span>
                  </div>
                  <div className="grid grid-cols-3 gap-2 text-center">
                    <div className="bg-white dark:bg-neutral-800 rounded-lg px-2 py-1.5 shadow-sm">
                      <div className="text-green-600 font-semibold">{stat?.online ?? NO_DATA}</div>
                      <div className="text-xs text-neutral-500 dark:text-neutral-400">online</div>
                    </div>
                    <div className="bg-white dark:bg-neutral-800 rounded-lg px-2 py-1.5 shadow-sm">
                      <div className="text-yellow-600 font-semibold">
                        {stat?.degraded ?? NO_DATA}
                      </div>
                      <div className="text-xs text-neutral-500 dark:text-neutral-400">degraded</div>
                    </div>
                    <div className="bg-white dark:bg-neutral-800 rounded-lg px-2 py-1.5 shadow-sm">
                      <div className="text-neutral-600 dark:text-neutral-400 font-semibold">
                        {stat?.offline ?? NO_DATA}
                      </div>
                      <div className="text-xs text-neutral-500 dark:text-neutral-400">offline</div>
                    </div>
                  </div>
                </div>
              </div>
              <div className="px-6 py-3 bg-white/50 dark:bg-neutral-800/50 border-t border-white/20 dark:border-neutral-700/30">
                <a
                  href={`/gateways?mode=${mode.id}`}
                  className={`text-sm font-medium ${mode.color} hover:underline`}
                >
                  View {mode.name} gateways &rarr;
                </a>
              </div>
            </div>
          );
        })}
      </div>
      <div className="bg-white dark:bg-neutral-800 rounded-xl border border-neutral-200 dark:border-neutral-700 p-6">
        <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
          STOA Gateway Architecture (ADR-024)
        </h2>
        <div className="prose prose-sm text-neutral-600 dark:text-neutral-400">
          <p>This dashboard shows four STOA Gateway runtime modes and the STOA Link agent.</p>
          <ul className="mt-2 space-y-1">
            <li>
              <strong className="text-neutral-900 dark:text-white">Edge MCP:</strong> Native MCP
              protocol with SSE transport for AI agents (Claude, GPT, etc.)
            </li>
            <li>
              <strong className="text-neutral-900 dark:text-white">Sidecar runtime:</strong> Policy
              enforcement for same-pod Kubernetes sidecars
            </li>
            <li>
              <strong className="text-neutral-900 dark:text-white">Proxy:</strong> Full inline proxy
              with request/response transformation
            </li>
            <li>
              <strong className="text-neutral-900 dark:text-white">Shadow:</strong> Passive traffic
              observation for auto-generating API contracts
            </li>
            <li>
              <strong className="text-neutral-900 dark:text-white">STOA Link:</strong> Lightweight
              agent bridging third-party gateways (Kong, Gravitee, webMethods) to the Control Plane
            </li>
          </ul>
        </div>
      </div>
    </div>
  );
}
