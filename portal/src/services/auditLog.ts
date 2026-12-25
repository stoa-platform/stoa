/**
 * Audit Log Service (CAB-1470)
 */

import { apiClient } from './api';
import type { AuditLogResponse, AuditLogFilters } from '../types';

async function getEntries(filters?: AuditLogFilters): Promise<AuditLogResponse> {
  const response = await apiClient.get<AuditLogResponse>('/v1/portal/audit-log', {
    params: filters,
  });
  return response.data;
}

export const auditLogService = {
  getEntries,
};
