/**
 * STOA Developer Portal - Application Hooks
 *
 * React Query hooks for consumer application operations.
 */

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { applicationsService, ListApplicationsParams } from '../services/applications';
import { usePortalEnvironment, type PortalEnvironment } from '../contexts/EnvironmentContext';
import type { Application, ApplicationCreateRequest, PaginatedResponse } from '../types';

/**
 * Hook to list user's applications
 */
export function useApplications(params?: ListApplicationsParams) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<PaginatedResponse<Application>>({
    queryKey: [activeEnvironment, 'applications', params],
    queryFn: () => applicationsService.listApplications(params),
    staleTime: 30 * 1000, // 30 seconds
  });
}

/**
 * Hook to get a single application by ID
 */
export function useApplication(id: string | undefined) {
  const { activeEnvironment } = usePortalEnvironment();
  return useQuery<Application>({
    queryKey: [activeEnvironment, 'application', id],
    queryFn: () => applicationsService.getApplication(id!),
    enabled: !!id,
    staleTime: 60 * 1000, // 1 minute
  });
}

/**
 * Hook to create a new application
 */
export function useCreateApplication() {
  const queryClient = useQueryClient();
  const { activeEnvironment } = usePortalEnvironment();

  return useMutation<Application, Error, ApplicationCreateRequest, PortalEnvironment>({
    gcTime: 0, // A creation response can contain a one-time credential.
    mutationFn: (data) => applicationsService.createApplication(data),
    onMutate: () => activeEnvironment,
    onSuccess: (_application, _request, environment) => {
      queryClient.invalidateQueries({ queryKey: [environment, 'applications'] });
    },
  });
}

/**
 * Hook to update an application
 */
export function useUpdateApplication(id: string) {
  const queryClient = useQueryClient();

  return useMutation<Application, Error, Partial<ApplicationCreateRequest>>({
    mutationFn: (data) => applicationsService.updateApplication(id, data),
    onSuccess: () => {
      // Invalidate both the list and the specific application
      queryClient.invalidateQueries({ queryKey: ['applications'] });
      queryClient.invalidateQueries({ queryKey: ['application', id] });
    },
  });
}

/**
 * Hook to delete an application
 */
export function useDeleteApplication() {
  const queryClient = useQueryClient();
  const { activeEnvironment } = usePortalEnvironment();

  return useMutation<void, Error, string, PortalEnvironment>({
    mutationFn: (id) => applicationsService.deleteApplication(id),
    onMutate: () => activeEnvironment,
    onSuccess: (_data, id, environment) => {
      queryClient.invalidateQueries({ queryKey: [environment, 'applications'] });
      queryClient.removeQueries({ queryKey: [environment, 'application', id] });
    },
  });
}

/**
 * Hook to regenerate client secret
 */
export function useRegenerateSecret(id: string) {
  const queryClient = useQueryClient();
  const { activeEnvironment } = usePortalEnvironment();

  return useMutation<{ client_secret: string }, Error, void, PortalEnvironment>({
    mutationFn: () => applicationsService.regenerateSecret(id),
    onMutate: () => activeEnvironment,
    onSuccess: (_data, _variables, environment) => {
      queryClient.invalidateQueries({ queryKey: [environment, 'application', id] });
    },
  });
}
