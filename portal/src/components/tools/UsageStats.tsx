/**
 * Usage Stats Component
 *
 * Displays tool usage statistics including:
 * - Calls this month
 * - Average latency
 * - Success rate
 * - Last called
 */

import { BarChart3, Clock, CheckCircle, Activity, TrendingUp, Calendar } from 'lucide-react';

interface UsageStatsProps {
  stats?: {
    callsThisMonth?: number;
    callsToday?: number;
    avgLatencyMs?: number;
    successRate?: number;
    lastCalledAt?: string;
    trend?: 'up' | 'down' | 'stable';
    errorCount?: number;
  };
  className?: string;
}

interface StatCardProps {
  icon: React.ComponentType<{ className?: string }>;
  iconColor: string;
  label: string;
  value: string | number;
  subtext?: string;
  trend?: 'up' | 'down' | 'stable';
}

function StatCard({ icon: Icon, iconColor, label, value, subtext, trend }: StatCardProps) {
  return (
    <div className="bg-neutral-50 dark:bg-neutral-800 rounded-lg p-4">
      <div className="flex items-start justify-between">
        <div className={`p-2 rounded-lg ${iconColor}`}>
          <Icon className="h-5 w-5" />
        </div>
        {trend && (
          <div
            className={`flex items-center gap-1 text-xs font-medium ${
              trend === 'up'
                ? 'text-green-600 dark:text-green-400'
                : trend === 'down'
                  ? 'text-red-600 dark:text-red-400'
                  : 'text-neutral-500 dark:text-neutral-400'
            }`}
          >
            <TrendingUp className={`h-3 w-3 ${trend === 'down' ? 'rotate-180' : ''}`} />
            {trend === 'up' ? 'Increasing' : trend === 'down' ? 'Decreasing' : 'Stable'}
          </div>
        )}
      </div>
      <div className="mt-3">
        <p className="text-2xl font-bold text-neutral-900 dark:text-white">{value}</p>
        <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-0.5">{label}</p>
        {subtext && <p className="text-xs text-muted mt-1">{subtext}</p>}
      </div>
    </div>
  );
}

function formatLatency(ms: number): string {
  if (ms < 1000) {
    return `${Math.round(ms)}ms`;
  }
  return `${(ms / 1000).toFixed(2)}s`;
}

function formatNumber(num: number): string {
  // Use 999950 because toFixed(1) would otherwise round 999950-999999 to 1000.0K
  if (num >= 999950) {
    return `${(num / 1000000).toFixed(1)}M`;
  }
  if (num >= 1000) {
    return `${(num / 1000).toFixed(1)}K`;
  }
  return num.toString();
}

function formatRelativeTime(dateString: string): string {
  const date = new Date(dateString);
  if (!Number.isFinite(date.getTime())) return '—';
  const now = new Date();
  const diffMs = now.getTime() - date.getTime();
  if (diffMs < 0) return '—';
  const diffMins = Math.floor(diffMs / 60000);
  const diffHours = Math.floor(diffMs / 3600000);
  const diffDays = Math.floor(diffMs / 86400000);

  if (diffMins < 1) return 'Just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  if (diffHours < 24) return `${diffHours}h ago`;
  if (diffDays < 7) return `${diffDays}d ago`;
  return date.toLocaleDateString();
}

export function UsageStats({ stats, className = '' }: UsageStatsProps) {
  const callsThisMonth = stats?.callsThisMonth;

  return (
    <div
      className={`bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-lg p-6 ${className}`}
    >
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-lg font-semibold text-neutral-900 dark:text-white">Usage Statistics</h2>
        <span className="text-xs text-neutral-500 dark:text-neutral-400 bg-neutral-100 dark:bg-neutral-700 px-2 py-1 rounded">
          This month
        </span>
      </div>

      {!stats || callsThisMonth == null ? (
        <p className="text-center py-8 text-sm text-neutral-500 dark:text-neutral-400">
          Usage statistics unavailable
        </p>
      ) : callsThisMonth === 0 ? (
        <div className="text-center py-8">
          <Activity className="h-12 w-12 text-neutral-300 dark:text-neutral-600 mx-auto mb-3" />
          <p className="text-neutral-500 dark:text-neutral-400 text-sm">
            No usage data available yet
          </p>
          <p className="text-muted text-xs mt-1">
            Statistics will appear once you start using this tool
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          {/* Calls This Month */}
          <StatCard
            icon={BarChart3}
            iconColor="bg-blue-100 dark:bg-blue-900/30 text-blue-600 dark:text-blue-400"
            label="Calls this month"
            value={formatNumber(callsThisMonth)}
            subtext={stats.callsToday ? `${stats.callsToday} today` : undefined}
            trend={stats.trend}
          />

          {/* Average Latency */}
          <StatCard
            icon={Clock}
            iconColor="bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400"
            label="Avg. latency"
            value={stats.avgLatencyMs != null ? formatLatency(stats.avgLatencyMs) : '-'}
            subtext="p50 response time"
          />

          {/* Success Rate */}
          <StatCard
            icon={stats.successRate && stats.successRate >= 99 ? CheckCircle : Activity}
            iconColor={
              stats.successRate && stats.successRate >= 99
                ? 'bg-green-100 dark:bg-green-900/30 text-green-600 dark:text-green-400'
                : stats.successRate && stats.successRate >= 95
                  ? 'bg-amber-100 dark:bg-amber-900/30 text-amber-600 dark:text-amber-400'
                  : 'bg-red-100 dark:bg-red-900/30 text-red-600 dark:text-red-400'
            }
            label="Success rate"
            value={stats.successRate != null ? `${stats.successRate.toFixed(1)}%` : '-'}
            subtext={stats.errorCount ? `${stats.errorCount} errors` : undefined}
          />

          {/* Last Called */}
          <StatCard
            icon={Calendar}
            iconColor="bg-purple-100 dark:bg-purple-900/30 text-purple-600 dark:text-purple-400"
            label="Last called"
            value={stats.lastCalledAt ? formatRelativeTime(stats.lastCalledAt) : '—'}
          />
        </div>
      )}
    </div>
  );
}

export default UsageStats;
