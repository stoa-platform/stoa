/**
 * Rate Limits Dashboard Service (CAB-1470)
 */

import axios from 'axios';
import { apiClient } from './api';
import type { RateLimitsResponse } from '../types';

async function getRateLimits(): Promise<RateLimitsResponse> {
  try {
    const response = await apiClient.get<RateLimitsResponse>('/v1/portal/rate-limits');
    return response.data;
  } catch (error) {
    if (axios.isAxiosError(error) && error.response?.status === 404) {
      return { rate_limits: [], total: 0 };
    }
    throw error;
  }
}

export const rateLimitsService = {
  getRateLimits,
};
