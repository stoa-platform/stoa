/**
 * STOA Developer Portal - MCP Subscription Hooks
 *
 * React Query hooks for MCP subscription operations.
 * Uses MCP Gateway endpoints (mcp.gostoa.dev)
 *
 * Reference: Linear CAB-247
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { usePortalEnvironment, type PortalEnvironment } from '../contexts/EnvironmentContext';
import {
  subscriptionsService,
  ListSubscriptionsParams,
  SubscriptionsListResponse,
  CreateSubscriptionResponse,
  RevealKeyResponse,
  ToggleTotpResponse,
} from '../services/subscriptions';
import type {
  MCPSubscription,
  MCPSubscriptionCreate,
  MCPSubscriptionConfig,
  APISubscription,
  KeyRotationResponse,
} from '../types';

/**
 * Hook to list user's MCP subscriptions
 */
export function useSubscriptions(params?: ListSubscriptionsParams) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<SubscriptionsListResponse>({
    queryKey: [activeEnvironment, 'subscriptions', params],
    queryFn: () => subscriptionsService.listSubscriptions(params),
    staleTime: 30 * 1000, // 30 seconds
  });
}

/**
 * Hook to get a single subscription by ID
 */
export function useSubscription(id: string | undefined) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<MCPSubscription>({
    queryKey: [activeEnvironment, 'subscription', id],
    queryFn: () => subscriptionsService.getSubscription(id!),
    enabled: !!id,
    staleTime: 60 * 1000, // 1 minute
  });
}

/**
 * Hook to get my subscriptions (convenience wrapper)
 */
export function useMySubscriptions() {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<MCPSubscription[]>({
    queryKey: [activeEnvironment, 'subscriptions', 'my'],
    queryFn: () => subscriptionsService.getMySubscriptions(),
    staleTime: 30 * 1000, // 30 seconds
  });
}

/**
 * Hook to create a subscription
 * Returns the subscription AND the API key (shown only once!)
 */
export function useCreateSubscription() {
  const queryClient = useQueryClient();

  return useMutation<CreateSubscriptionResponse, Error, MCPSubscriptionCreate>({
    mutationFn: (data) => subscriptionsService.createSubscription(data),
    onSuccess: () => {
      // Invalidate subscriptions list
      queryClient.invalidateQueries({ queryKey: ['subscriptions'] });
    },
  });
}

/**
 * Hook to revoke a subscription
 */
export function useRevokeSubscription() {
  const queryClient = useQueryClient();
  const { activeEnvironment } = usePortalEnvironment();

  return useMutation<void, Error, string, PortalEnvironment>({
    mutationFn: (id) => subscriptionsService.revokeSubscription(id),
    onMutate: () => activeEnvironment,
    onSuccess: (_, id, environment) => {
      queryClient.invalidateQueries({ queryKey: [environment, 'subscriptions'] });
      queryClient.invalidateQueries({ queryKey: [environment, 'subscription', id] });
    },
  });
}

/**
 * Hook to regenerate API key for a subscription
 */
export function useRegenerateApiKey() {
  const queryClient = useQueryClient();

  return useMutation<{ api_key: string }, Error, string>({
    mutationFn: (id) => subscriptionsService.regenerateApiKey(id),
    onSuccess: (_, id) => {
      // Invalidate specific subscription
      queryClient.invalidateQueries({ queryKey: ['subscription', id] });
    },
  });
}

/**
 * Hook to get claude_desktop_config.json export
 */
export function useSubscriptionConfig(id: string | undefined) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<MCPSubscriptionConfig>({
    queryKey: [activeEnvironment, 'subscription', id, 'config'],
    queryFn: () => subscriptionsService.getConfigExport(id!),
    enabled: !!id,
    staleTime: 5 * 60 * 1000, // 5 minutes - config doesn't change often
  });
}

/**
 * Hook to reveal API key (requires 2FA if enabled)
 *
 * ⚠️ If TOTP is required but token doesn't have TOTP ACR, returns 403.
 * The UI should handle step-up authentication flow.
 */
export function useRevealApiKey() {
  return useMutation<RevealKeyResponse, Error, { id: string; totpCode?: string }>({
    mutationFn: ({ id, totpCode }) => subscriptionsService.revealApiKey(id, totpCode),
  });
}

/**
 * Hook to toggle TOTP requirement for key reveal
 */
export function useToggleTotpRequirement() {
  const queryClient = useQueryClient();

  return useMutation<ToggleTotpResponse, Error, { id: string; enabled: boolean }>({
    mutationFn: ({ id, enabled }) => subscriptionsService.toggleTotpRequirement(id, enabled),
    onSuccess: (_, { id }) => {
      // Invalidate subscriptions to reflect new totp_required status
      queryClient.invalidateQueries({ queryKey: ['subscriptions'] });
      queryClient.invalidateQueries({ queryKey: ['subscription', id] });
    },
  });
}

// ============ Key Rotation Hooks (CAB-314) ============

/**
 * Hook to rotate API key with grace period
 *
 * Returns the new API key (shown only once!) and grace period info.
 * The old key remains valid for the grace period.
 */
export function useRotateApiKey() {
  const queryClient = useQueryClient();

  return useMutation<KeyRotationResponse, Error, { id: string; gracePeriodHours?: number }>({
    mutationFn: ({ id, gracePeriodHours }) =>
      subscriptionsService.rotateApiKey(
        id,
        gracePeriodHours ? { grace_period_hours: gracePeriodHours } : undefined
      ),
    onSuccess: (_, { id }) => {
      // Invalidate subscriptions to reflect new key prefix
      queryClient.invalidateQueries({ queryKey: ['subscriptions'] });
      queryClient.invalidateQueries({ queryKey: ['subscription', id] });
    },
  });
}

/**
 * Hook to get subscription with rotation info
 */
export function useSubscriptionRotationInfo(id: string | undefined) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<MCPSubscription>({
    queryKey: [activeEnvironment, 'subscription', id, 'rotation-info'],
    queryFn: () => subscriptionsService.getRotationInfo(id!),
    enabled: !!id,
    staleTime: 30 * 1000, // 30 seconds
  });
}

// ============ API Subscriptions (Control-Plane API) ============
// API Subscriptions (apps subscribing to REST APIs) are separate from MCP Subscriptions.
// Uses Control-Plane API endpoints (/v1/subscriptions)
// Reference: CAB-483

import {
  apiSubscriptionsService,
  CreateAPISubscriptionRequest,
} from '../services/apiSubscriptions';

export interface SubscribeToAPIRequest {
  applicationId: string;
  applicationName: string;
  apiId: string;
  apiName: string;
  apiVersion: string;
  tenantId: string;
  planId?: string;
  planName?: string;
  reconcileOwner?: string;
}

export interface SubscribeToAPIResponse {
  subscription: APISubscription;
  oauthClientId: string | null;
  provisioningStatus: string | null;
  provisioningError: string | null;
}

/**
 * Hook to subscribe an application to an API
 * Uses OAuth2 client_credentials — no API key generated.
 */
export function useSubscribe() {
  const queryClient = useQueryClient();

  return useMutation<SubscribeToAPIResponse, Error, SubscribeToAPIRequest>({
    mutationFn: async (data) => {
      const request: CreateAPISubscriptionRequest = {
        application_id: data.applicationId,
        application_name: data.applicationName,
        api_id: data.apiId,
        api_name: data.apiName,
        api_version: data.apiVersion,
        tenant_id: data.tenantId,
        plan_id: data.planId,
        plan_name: data.planName,
      };

      const existing = data.reconcileOwner
        ? await apiSubscriptionsService.findOwned(request, data.reconcileOwner)
        : undefined;
      const response = existing ?? (await apiSubscriptionsService.createSubscription(request));

      const subscription: APISubscription = {
        id: response.id,
        applicationId: response.application_id,
        applicationName: response.application_name,
        apiId: response.api_id,
        apiName: response.api_name,
        apiVersion: response.api_version,
        tenantId: response.tenant_id,
        planId: response.plan_id || undefined,
        planName: response.plan_name || undefined,
        status: response.status,
        apiKeyPrefix: response.api_key_prefix || undefined,
        provisioningStatus: response.provisioning_status || undefined,
        provisioningError: response.provisioning_error || undefined,
        gatewayAppId: response.gateway_app_id || undefined,
        createdAt: response.created_at,
        expiresAt: response.expires_at || undefined,
      };

      return {
        subscription,
        oauthClientId: response.oauth_client_id,
        provisioningStatus: response.provisioning_status ?? null,
        provisioningError: response.provisioning_error ?? null,
      };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['api-subscriptions'] });
      queryClient.invalidateQueries({ queryKey: ['my-api-subscriptions'] });
    },
  });
}

/**
 * Hook to get my API subscriptions
 */
export function useMyAPISubscriptions() {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<APISubscription[]>({
    queryKey: [activeEnvironment, 'my-api-subscriptions'],
    queryFn: () => apiSubscriptionsService.getMySubscriptionsFormatted(),
    staleTime: 30 * 1000, // 30 seconds
  });
}

/**
 * Hook to get subscriptions for an application
 * Uses server-side filtering via application_id parameter
 * Falls back to client-side filtering if backend doesn't fully support it
 */
export function useApplicationSubscriptions(applicationId: string | undefined) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<APISubscription[]>({
    queryKey: [activeEnvironment, 'my-api-subscriptions', { application_id: applicationId }],
    queryFn: async () => {
      if (!applicationId) return [];
      // Request with application_id filter for server-side filtering
      const response = await apiSubscriptionsService.listMySubscriptions({
        application_id: applicationId,
      });
      const subscriptions = response.items.map((item) => ({
        id: item.id,
        applicationId: item.application_id,
        applicationName: item.application_name,
        apiId: item.api_id,
        apiName: item.api_name,
        apiVersion: item.api_version,
        tenantId: item.tenant_id,
        planId: item.plan_id || undefined,
        planName: item.plan_name || undefined,
        status: item.status,
        apiKeyPrefix: item.api_key_prefix || undefined,
        provisioningStatus: item.provisioning_status || undefined,
        provisioningError: item.provisioning_error || undefined,
        gatewayAppId: item.gateway_app_id || undefined,
        createdAt: item.created_at,
        expiresAt: item.expires_at || undefined,
      }));
      // Client-side filter as fallback if backend doesn't filter
      return subscriptions.filter((sub) => sub.applicationId === applicationId);
    },
    enabled: !!applicationId,
    staleTime: 30 * 1000, // 30 seconds
  });
}

/**
 * Hook to cancel an API subscription
 */
export function useCancelSubscription() {
  const queryClient = useQueryClient();

  return useMutation<void, Error, string>({
    mutationFn: (subscriptionId) => apiSubscriptionsService.cancelSubscription(subscriptionId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['api-subscriptions'] });
      queryClient.invalidateQueries({ queryKey: ['my-api-subscriptions'] });
    },
  });
}
