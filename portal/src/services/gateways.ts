/**
 * STOA Developer Portal - Gateway Instances Service
 *
 * Service for browsing and monitoring gateway instances.
 * Uses /v1/admin/gateways endpoints.
 */

import { apiClient } from './api';
import type { GatewayInstance, GatewayInstancesResponse, GatewayModeStats } from '../types';

export interface ListGatewaysParams {
  page?: number;
  pageSize?: number;
  gateway_type?: string;
  environment?: string;
  status?: string;
}

function logGatewayError(context: string, error: unknown): void {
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

export const gatewaysService = {
  listGateways: async (params?: ListGatewaysParams): Promise<GatewayInstancesResponse> => {
    try {
      const response = await apiClient.get<GatewayInstancesResponse>('/v1/admin/gateways', {
        params: {
          page: params?.page || 1,
          page_size: params?.pageSize || 20,
          gateway_type: params?.gateway_type,
          environment: params?.environment,
          status: params?.status,
        },
      });
      return response.data;
    } catch (error) {
      logGatewayError('Failed to fetch gateways', error);
      return { items: [], total: 0, page: 1, page_size: 20 };
    }
  },

  getGateway: async (id: string): Promise<GatewayInstance | null> => {
    try {
      const response = await apiClient.get<GatewayInstance>(`/v1/admin/gateways/${id}`);
      return response.data;
    } catch (error) {
      logGatewayError('Failed to fetch gateway', error);
      return null;
    }
  },

  getModeStats: async (): Promise<GatewayModeStats[]> => {
    try {
      const response = await apiClient.get<GatewayModeStats[]>('/v1/admin/gateways/modes/stats');
      return response.data;
    } catch (error) {
      logGatewayError('Failed to fetch mode stats', error);
      return [];
    }
  },

  triggerHealthCheck: async (id: string): Promise<boolean> => {
    try {
      await apiClient.post(`/v1/admin/gateways/${id}/health`);
      return true;
    } catch (error) {
      logGatewayError('Failed to trigger health check for gateway', error);
      return false;
    }
  },
};

export default gatewaysService;
