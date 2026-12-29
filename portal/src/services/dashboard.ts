/**
 * STOA Developer Portal - Dashboard Service (CAB-299)
 *
 * Aggregates stats from multiple sources for the home dashboard.
 */

import { apiClient } from './api';
import { mcpClient } from './mcpClient';
import type { DashboardStats, DashboardData, RecentActivityItem } from '../types';

/**
 * Fetch dashboard stats from backend
 * GET /v1/dashboard/stats
 */
async function getStats(): Promise<DashboardStats> {
  try {
    const response = await apiClient.get<DashboardStats>('/v1/dashboard/stats');
    return response.data;
  } catch {
    // Fallback: aggregate from existing endpoints
    console.warn('Dashboard stats endpoint not available, using fallback');
    return getFallbackStats();
  }
}

/**
 * Fallback: aggregate stats from existing endpoints.
 * A source that fails yields null, never a made-up zero.
 */
async function getFallbackStats(): Promise<DashboardStats> {
  const [toolsResponse, subscriptionsResponse, usageResponse] = await Promise.allSettled([
    mcpClient.get('/mcp/v1/tools'),
    mcpClient.get('/subscriptions', { params: { page_size: 100 } }), // Reasonable limit for counting
    apiClient.get('/v1/usage/me'),
  ]);

  // Extract tools count
  let toolsAvailable: number | null = null;
  if (toolsResponse.status === 'fulfilled') {
    const data = toolsResponse.value.data;
    toolsAvailable = Array.isArray(data)
      ? data.length
      : (data?.total_count ?? data?.tools?.length ?? null);
  }

  // Extract subscriptions count
  let activeSubscriptions: number | null = null;
  if (subscriptionsResponse.status === 'fulfilled') {
    const data = subscriptionsResponse.value.data;
    if (Array.isArray(data?.subscriptions)) {
      activeSubscriptions = data.subscriptions.filter(
        (s: { status: string }) => s.status === 'active'
      ).length;
    }
  }

  // Extract API calls this week
  let apiCallsThisWeek: number | null = null;
  let restCallsIncluded: boolean | undefined;
  if (usageResponse.status === 'fulfilled') {
    const data = usageResponse.value.data;
    apiCallsThisWeek = data?.this_week?.total_calls ?? null;
    restCallsIncluded = data?.rest_calls_included;
  }

  return {
    tools_available: toolsAvailable,
    active_subscriptions: activeSubscriptions,
    api_calls_this_week: apiCallsThisWeek,
    rest_calls_included: restCallsIncluded,
  };
}

/**
 * Fetch recent activity
 * GET /v1/dashboard/activity
 */
async function getRecentActivity(limit: number = 5): Promise<RecentActivityItem[]> {
  try {
    const response = await apiClient.get<{ activity: RecentActivityItem[] }>(
      '/v1/dashboard/activity',
      { params: { limit } }
    );
    return response.data.activity;
  } catch {
    // Fallback: use recent calls from usage API
    console.warn('Dashboard activity endpoint not available, using fallback');
    return getFallbackActivity(limit);
  }
}

/**
 * Fallback: derive activity from recent calls.
 * Throws when they cannot be read either: an outage is not an empty history.
 */
async function getFallbackActivity(limit: number): Promise<RecentActivityItem[]> {
  const response = await apiClient.get('/v1/usage/me/calls', { params: { limit } });
  const calls = response.data?.calls || [];

  return calls.map(
    (call: {
      id: string;
      tool_id: string;
      tool_name?: string;
      timestamp: string;
      status: string;
      latency_ms?: number;
    }) => ({
      id: call.id,
      type: 'api.call' as const,
      title: `API call to ${call.tool_name || call.tool_id}`,
      description:
        call.status === 'success' ? `Completed in ${call.latency_ms}ms` : `Failed: ${call.status}`,
      tool_id: call.tool_id,
      tool_name: call.tool_name,
      timestamp: call.timestamp,
    })
  );
}

/**
 * Fetch complete dashboard data
 */
async function getDashboard(): Promise<DashboardData> {
  const [stats, activity] = await Promise.all([getStats(), getRecentActivity()]);

  return {
    stats,
    recent_activity: activity,
  };
}

export const dashboardService = {
  getStats,
  getRecentActivity,
  getDashboard,
};

export default dashboardService;
