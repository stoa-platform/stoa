/**
 * Notifications Service (CAB-1470)
 */

import { apiClient } from './api';
import type { NotificationsResponse } from '../types';

async function getNotifications(): Promise<NotificationsResponse> {
  const response = await apiClient.get<NotificationsResponse>('/v1/portal/notifications', {
    validateStatus: (status) => (status >= 200 && status < 300) || status === 404,
  });
  if (response.status === 404) {
    return { notifications: [], total: 0, unread_count: 0 };
  }
  return response.data;
}

async function getUnreadCount(): Promise<number> {
  try {
    const response = await apiClient.get<{ unread_count: number }>(
      '/v1/portal/notifications/unread-count'
    );
    return response.data.unread_count;
  } catch {
    return 0;
  }
}

async function markAsRead(notificationId: string): Promise<void> {
  await apiClient.patch(`/v1/portal/notifications/${notificationId}/read`);
}

async function markAllAsRead(): Promise<void> {
  await apiClient.post('/v1/portal/notifications/mark-all-read');
}

export const notificationsService = {
  getNotifications,
  getUnreadCount,
  markAsRead,
  markAllAsRead,
};
