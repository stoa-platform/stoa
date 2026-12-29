import { useState, useEffect } from 'react';
import { Activity, TrendingUp, Clock, AlertCircle, Calendar, BarChart3 } from 'lucide-react';
import { mcpGatewayService } from '../../services/mcpGatewayApi';
import { UsageChart, UsageStatsCard } from '../../components/tools';
import { CardSkeleton } from '@stoa/shared/components/Skeleton';
import type { Schemas } from '@stoa/shared/api-types';

type PeriodType = 'today' | 'this_week' | 'this_month';

const PERIODS: { value: PeriodType; label: string }[] = [
  { value: 'today', label: 'Today' },
  { value: 'this_week', label: 'Last 7 days' },
  { value: 'this_month', label: 'Last 30 days' },
];

export function UsageDashboard() {
  const [usage, setUsage] = useState<Schemas['UsageSummary'] | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [period, setPeriod] = useState<PeriodType>('this_week');

  useEffect(() => {
    let cancelled = false;
    mcpGatewayService
      .getMyUsage()
      .then((summary) => {
        if (!cancelled) setUsage(summary);
      })
      .catch(() => {
        console.error('Failed to load usage');
        if (!cancelled) setFailed(true);
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (loading) {
    return (
      <div className="space-y-6">
        <div className="h-8 w-48 bg-neutral-200 rounded animate-pulse" />
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <CardSkeleton key={i} className="h-24" />
          ))}
        </div>
        <CardSkeleton className="h-80" />
      </div>
    );
  }

  const stats = usage?.[period];
  const hasCalls = stats !== undefined && stats.total_calls > 0;
  const dailyCalls = usage?.daily_calls ?? [];
  const topTools = usage?.top_tools ?? [];

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">Usage Dashboard</h1>
          <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
            Monitor your AI tool usage
          </p>
        </div>
        <div className="flex items-center gap-3">
          {/* Period Selector */}
          <div className="flex items-center gap-2">
            <Calendar className="h-4 w-4 text-muted" />
            <select
              aria-label="Period"
              value={period}
              onChange={(e) => setPeriod(e.target.value as PeriodType)}
              className="border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              {PERIODS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>

      {/* Error */}
      {failed && (
        <div
          role="alert"
          className="flex items-center gap-2 p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-red-700 dark:text-red-400"
        >
          <AlertCircle className="h-5 w-5 flex-shrink-0" />
          <span className="text-sm">Usage data is unavailable. Try again later.</span>
        </div>
      )}

      {stats ? (
        <>
          {/* Stats Cards */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <UsageStatsCard
              title="Total Calls"
              value={stats.total_calls.toLocaleString()}
              subtitle={PERIODS.find((option) => option.value === period)?.label}
              icon={<Activity className="h-5 w-5" />}
              color="blue"
            />
            <UsageStatsCard
              title="Success Rate"
              value={hasCalls ? `${stats.success_rate.toFixed(1)}%` : '—'}
              subtitle="Successful invocations"
              icon={<TrendingUp className="h-5 w-5" />}
              color="green"
            />
            <UsageStatsCard
              title="Avg Latency"
              value={hasCalls ? `${stats.avg_latency_ms}ms` : '—'}
              subtitle="Response time"
              icon={<Clock className="h-5 w-5" />}
              color="orange"
            />
          </div>

          {dailyCalls.length > 0 && (
            <UsageChart
              data={dailyCalls.map(({ date, calls }) => ({ timestamp: date, calls }))}
              metric="calls"
              title="API Calls (last 7 days)"
              height={200}
            />
          )}

          {/* Tool Breakdown */}
          {topTools.length > 0 && (
            <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700">
              <div className="px-6 py-4 border-b border-neutral-200 dark:border-neutral-700">
                <h3 className="text-lg font-medium text-neutral-900 dark:text-white">
                  Most used tools (last 30 days)
                </h3>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full">
                  <thead className="bg-neutral-50 dark:bg-neutral-700">
                    <tr>
                      <th className="px-6 py-3 text-left text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                        Tool
                      </th>
                      <th className="px-6 py-3 text-right text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                        Calls
                      </th>
                      <th className="px-6 py-3 text-right text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                        Success Rate
                      </th>
                      <th className="px-6 py-3 text-right text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase tracking-wider">
                        Avg Latency
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-neutral-200 dark:divide-neutral-700">
                    {topTools.map((tool) => (
                      <tr
                        key={tool.tool_id}
                        className="hover:bg-neutral-50 dark:hover:bg-neutral-700"
                      >
                        <td className="px-6 py-4 text-sm font-medium text-neutral-900 dark:text-white">
                          {tool.tool_name}
                        </td>
                        <td className="px-6 py-4 text-sm text-neutral-600 dark:text-neutral-300 text-right">
                          {tool.call_count.toLocaleString()}
                        </td>
                        <td className="px-6 py-4 text-sm text-neutral-600 dark:text-neutral-300 text-right">
                          {tool.call_count > 0 ? `${tool.success_rate.toFixed(1)}%` : '—'}
                        </td>
                        <td className="px-6 py-4 text-sm text-neutral-600 dark:text-neutral-300 text-right">
                          {tool.call_count > 0 ? `${tool.avg_latency_ms}ms` : '—'}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </>
      ) : failed ? null : (
        <div className="text-center py-12 bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700">
          <BarChart3 className="h-12 w-12 text-neutral-300 dark:text-neutral-600 mx-auto mb-4" />
          <h3 className="text-lg font-medium text-neutral-900 dark:text-white mb-2">
            No usage data yet
          </h3>
          <p className="text-sm text-neutral-500 dark:text-neutral-400">
            Start using AI tools to see your usage metrics here
          </p>
        </div>
      )}
    </div>
  );
}
