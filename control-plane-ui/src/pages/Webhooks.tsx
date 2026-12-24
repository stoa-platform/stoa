import { Form, FormError } from '@stoa/shared/components/Field';
import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
/**
 * Webhooks Management Page (CAB-1647)
 *
 * Console page for managing tenant webhook configurations.
 * Ported from Portal (ADR-055: Portal/Console Governance).
 */

import { useState, useCallback } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  Webhook,
  Plus,
  Trash2,
  Edit2,
  Play,
  History,
  CheckCircle,
  XCircle,
  AlertCircle,
  RefreshCw,
  Loader2,
  ToggleLeft,
  ToggleRight,
  ExternalLink,
} from 'lucide-react';
import { ConfirmDialog } from '@stoa/shared/components/ConfirmDialog';
import { useToastActions } from '@stoa/shared/components/Toast';
import { useAuth } from '../contexts/AuthContext';
import { apiService } from '../services/api';
import type {
  TenantWebhook,
  WebhookDelivery,
  WebhookEventType,
  WebhookListResponse,
  WebhookDeliveryListResponse,
} from '../types';
import type { Schemas } from '@stoa/shared/api-types';
import { SubNav } from '../components/SubNav';
import { applicationsTabs } from '../components/subNavGroups';

// Available webhook events
const WEBHOOK_EVENTS: { value: WebhookEventType; label: string; description: string }[] = [
  { value: '*', label: 'All Events', description: 'Receive all subscription events' },
  {
    value: 'subscription.created',
    label: 'Created',
    description: 'When a new subscription is requested',
  },
  {
    value: 'subscription.approved',
    label: 'Approved',
    description: 'When a subscription is approved',
  },
  {
    value: 'subscription.revoked',
    label: 'Revoked',
    description: 'When a subscription is revoked',
  },
  {
    value: 'subscription.key_rotated',
    label: 'Key Rotated',
    description: 'When an API key is rotated',
  },
  {
    value: 'subscription.expired',
    label: 'Expired',
    description: 'When a subscription expires',
  },
];

const statusConfig: Record<string, { label: string; color: string; icon: typeof CheckCircle }> = {
  success: {
    label: 'Delivered',
    color: 'text-green-600 bg-green-100 dark:bg-green-900/30',
    icon: CheckCircle,
  },
  failed: {
    label: 'Failed',
    color: 'text-red-600 bg-red-100 dark:bg-red-900/30',
    icon: XCircle,
  },
  pending: {
    label: 'Pending',
    color: 'text-yellow-600 bg-yellow-100 dark:bg-yellow-900/30',
    icon: AlertCircle,
  },
  retrying: {
    label: 'Retrying',
    color: 'text-blue-600 bg-blue-100 dark:bg-blue-900/30',
    icon: RefreshCw,
  },
};

export function Webhooks() {
  const { user } = useAuth();
  const toast = useToastActions();
  const queryClient = useQueryClient();
  const [selectedTenantId, setSelectedTenantId] = useState('');
  const [tenantDraft, setTenantDraft] = useState('');

  const tenantId = user?.tenant_id || selectedTenantId;
  const isAdmin = user?.roles?.includes('cpi-admin');

  const [showCreateModal, setShowCreateModal] = useState(false);
  const [editingWebhook, setEditingWebhook] = useState<TenantWebhook | null>(null);
  const [viewingDeliveries, setViewingDeliveries] = useState<string | null>(null);
  const [testingWebhook, setTestingWebhook] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [deleteWebhookId, setDeleteWebhookId] = useState<string | null>(null);

  const {
    data: webhooksData,
    isLoading,
    isError,
    refetch,
  } = useQuery<WebhookListResponse>({
    queryKey: ['webhooks', tenantId],
    queryFn: () => apiService.getWebhooks(tenantId),
    enabled: !!tenantId,
  });

  const createMutation = useMutation({
    mutationFn: (data: Schemas['WebhookCreate']) => apiService.createWebhook(tenantId, data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['webhooks', tenantId] }),
  });

  const updateMutation = useMutation({
    mutationFn: ({ webhookId, data }: { webhookId: string; data: Schemas['WebhookUpdate'] }) =>
      apiService.updateWebhook(tenantId, webhookId, data),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['webhooks', tenantId] }),
  });

  const deleteMutation = useMutation({
    mutationFn: (webhookId: string) => apiService.deleteWebhook(tenantId, webhookId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ['webhooks', tenantId] }),
  });

  const testMutation = useMutation({
    mutationFn: (webhookId: string) => apiService.testWebhook(tenantId, webhookId),
  });

  const handleCreate = useCallback(
    async (data: Schemas['WebhookCreate']) => {
      try {
        await createMutation.mutateAsync(data);
        toast.success('Webhook created', 'Your webhook has been created successfully.');
        setShowCreateModal(false);
      } catch (error) {
        toast.error(
          'Failed to create webhook',
          error instanceof Error ? error.message : 'An error occurred'
        );
      }
    },
    [createMutation, toast]
  );

  const handleUpdate = useCallback(
    async (webhookId: string, data: Schemas['WebhookUpdate']) => {
      try {
        await updateMutation.mutateAsync({ webhookId, data });
        toast.success('Webhook updated', 'Your changes have been saved.');
        setEditingWebhook(null);
      } catch (error) {
        toast.error(
          'Failed to update webhook',
          error instanceof Error ? error.message : 'An error occurred'
        );
      }
    },
    [updateMutation, toast]
  );

  const confirmDelete = useCallback(async () => {
    if (!deleteWebhookId) return;
    try {
      await deleteMutation.mutateAsync(deleteWebhookId);
      toast.success('Webhook deleted', 'The webhook has been removed.');
    } catch (error) {
      toast.error(
        'Failed to delete webhook',
        error instanceof Error ? error.message : 'An error occurred'
      );
    } finally {
      setDeleteWebhookId(null);
    }
  }, [deleteWebhookId, deleteMutation, toast]);

  const handleToggleEnabled = useCallback(
    async (webhook: TenantWebhook) => {
      try {
        await updateMutation.mutateAsync({
          webhookId: webhook.id,
          data: { enabled: !webhook.enabled },
        });
        toast.success(
          webhook.enabled ? 'Webhook disabled' : 'Webhook enabled',
          `The webhook is now ${webhook.enabled ? 'disabled' : 'active'}.`
        );
      } catch (error) {
        toast.error(
          'Failed to toggle webhook',
          error instanceof Error ? error.message : 'An error occurred'
        );
      }
    },
    [updateMutation, toast]
  );

  const handleTest = useCallback(
    async (webhookId: string) => {
      setTestingWebhook(webhookId);
      setTestResult(null);
      try {
        const result = await testMutation.mutateAsync(webhookId);
        setTestResult({
          success: result.success,
          message: result.success
            ? `Test delivered successfully (${result.status_code})`
            : result.error || 'Test failed',
        });
      } catch (error) {
        setTestResult({
          success: false,
          message: error instanceof Error ? error.message : 'Test failed',
        });
      } finally {
        setTestingWebhook(null);
      }
    },
    [testMutation]
  );

  // Admin tenant selector
  if (!tenantId && isAdmin) {
    return (
      <div className="max-w-4xl mx-auto p-6">
        <div className="bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-lg p-6">
          <div className="flex items-center gap-3 mb-4">
            <Webhook className="h-8 w-8 text-primary-600" />
            <h2 className="text-xl font-semibold text-neutral-900 dark:text-white">
              Webhook Management
            </h2>
          </div>
          <p className="text-neutral-600 dark:text-neutral-400 mb-4">
            As a platform administrator, enter the tenant ID to manage webhooks for:
          </p>
          <form
            className="flex gap-3"
            onSubmit={(e) => {
              e.preventDefault();
              setSelectedTenantId(tenantDraft.trim());
            }}
          >
            <input
              aria-label="Enter tenant ID (e.g., acme, team-alpha)"
              type="text"
              value={tenantDraft}
              onChange={(e) => setTenantDraft(e.target.value)}
              placeholder="Enter tenant ID (e.g., acme, team-alpha)"
              className="flex-1 px-4 py-2 border border-neutral-300 dark:bg-neutral-800 dark:border-neutral-600 dark:text-white rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
            />
            <button
              type="submit"
              disabled={!tenantDraft.trim()}
              className="px-6 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors font-medium disabled:opacity-50"
            >
              Load Webhooks
            </button>
          </form>
        </div>
      </div>
    );
  }

  if (!tenantId) {
    return (
      <div className="max-w-4xl mx-auto p-6">
        <div className="bg-yellow-50 dark:bg-yellow-900/20 border border-yellow-200 dark:border-yellow-800 rounded-lg p-6 text-center">
          <AlertCircle className="h-12 w-12 text-yellow-500 mx-auto mb-4" />
          <h3 className="text-lg font-medium text-yellow-800 dark:text-yellow-200">
            Tenant Required
          </h3>
          <p className="text-yellow-700 dark:text-yellow-400 mt-2">
            You need to be associated with a tenant to manage webhooks. Contact your administrator
            to be assigned to a tenant.
          </p>
        </div>
      </div>
    );
  }

  return (
    <div className="max-w-6xl mx-auto p-6 space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white flex items-center gap-3">
            <Webhook className="h-7 w-7 text-primary-600" />
            Webhook Notifications
          </h1>
          <p className="text-neutral-500 dark:text-neutral-400 mt-1">
            Configure webhooks to receive notifications for subscription events
          </p>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors font-medium"
        >
          <Plus className="h-4 w-4" />
          Add Webhook
        </button>
      </div>

      {/* Contextual sub-navigation (CAB-1785) */}
      <SubNav tabs={applicationsTabs} />

      {/* Test Result Toast */}
      {testResult && (
        <div
          className={`fixed top-4 right-4 z-50 p-4 rounded-lg shadow-lg ${
            testResult.success
              ? 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-400'
              : 'bg-red-100 dark:bg-red-900/30 text-red-800 dark:text-red-400'
          }`}
        >
          <div className="flex items-center gap-2">
            {testResult.success ? (
              <CheckCircle className="h-5 w-5" />
            ) : (
              <XCircle className="h-5 w-5" />
            )}
            <span className="font-medium">{testResult.message}</span>
            <button
              onClick={() => setTestResult(null)}
              className="ml-4 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300"
            >
              &times;
            </button>
          </div>
        </div>
      )}

      {/* Loading State */}
      {isLoading && (
        <div className="flex items-center justify-center py-12">
          <Loader2 className="h-8 w-8 animate-spin text-primary-600" />
        </div>
      )}

      {/* Error State */}
      {isError && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-6 text-center">
          <XCircle className="h-12 w-12 text-red-500 mx-auto mb-4" />
          <h3 className="text-lg font-medium text-red-800 dark:text-red-200">
            Failed to load webhooks
          </h3>
          <button
            onClick={() => refetch()}
            className="mt-4 text-red-600 hover:text-red-700 font-medium"
          >
            Try again
          </button>
        </div>
      )}

      {/* Webhooks List */}
      {webhooksData && (
        <div className="space-y-4">
          {webhooksData.items.length === 0 ? (
            <div className="bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-lg p-12 text-center">
              <Webhook className="h-16 w-16 text-neutral-300 dark:text-neutral-600 mx-auto mb-4" />
              <h3 className="text-lg font-medium text-neutral-700 dark:text-neutral-300">
                No webhooks configured
              </h3>
              <p className="text-neutral-500 dark:text-neutral-400 mt-2">
                Create your first webhook to start receiving subscription event notifications.
              </p>
              <button
                onClick={() => setShowCreateModal(true)}
                className="mt-6 inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors font-medium"
              >
                <Plus className="h-4 w-4" />
                Add Webhook
              </button>
            </div>
          ) : (
            webhooksData.items.map((webhook) => (
              <WebhookCard
                key={webhook.id}
                webhook={webhook}
                onEdit={() => setEditingWebhook(webhook)}
                onDelete={() => setDeleteWebhookId(webhook.id)}
                onToggle={() => handleToggleEnabled(webhook)}
                onTest={() => handleTest(webhook.id)}
                onViewDeliveries={() => setViewingDeliveries(webhook.id)}
                isToggling={updateMutation.isPending}
                isTesting={testingWebhook === webhook.id}
              />
            ))
          )}
        </div>
      )}

      {/* Create/Edit Modal */}
      {(showCreateModal || editingWebhook) && (
        <WebhookModal
          webhook={editingWebhook}
          onClose={() => {
            setShowCreateModal(false);
            setEditingWebhook(null);
          }}
          onSave={(data) =>
            editingWebhook
              ? handleUpdate(editingWebhook.id, data)
              : handleCreate(data as Schemas['WebhookCreate'])
          }
          isLoading={createMutation.isPending || updateMutation.isPending}
        />
      )}

      {/* Deliveries Modal */}
      {viewingDeliveries && (
        <DeliveriesModal
          tenantId={tenantId}
          webhookId={viewingDeliveries}
          onClose={() => setViewingDeliveries(null)}
        />
      )}

      {/* Delete Confirmation Dialog */}
      <ConfirmDialog
        open={!!deleteWebhookId}
        title="Delete Webhook"
        message="Are you sure you want to delete this webhook? This action cannot be undone."
        confirmLabel="Delete"
        variant="danger"
        onConfirm={confirmDelete}
        onCancel={() => setDeleteWebhookId(null)}
        loading={deleteMutation.isPending}
      />
    </div>
  );
}

// ============ Webhook Card Component ============

interface WebhookCardProps {
  webhook: TenantWebhook;
  onEdit: () => void;
  onDelete: () => void;
  onToggle: () => void;
  onTest: () => void;
  onViewDeliveries: () => void;
  isToggling: boolean;
  isTesting: boolean;
}

function WebhookCard({
  webhook,
  onEdit,
  onDelete,
  onToggle,
  onTest,
  onViewDeliveries,
  isToggling,
  isTesting,
}: WebhookCardProps) {
  return (
    <div
      className={`bg-white dark:bg-neutral-800 border rounded-lg p-6 ${
        webhook.enabled
          ? 'border-neutral-200 dark:border-neutral-700'
          : 'border-neutral-200 dark:border-neutral-700 opacity-60'
      }`}
    >
      <div className="flex items-start justify-between">
        <div className="flex-1">
          <div className="flex items-center gap-3">
            <h3 className="text-lg font-semibold text-neutral-900 dark:text-white">
              {webhook.name}
            </h3>
            <span
              className={`px-2 py-0.5 text-xs font-medium rounded-full ${
                webhook.enabled
                  ? 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400'
                  : 'bg-neutral-100 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-400'
              }`}
            >
              {webhook.enabled ? 'Active' : 'Disabled'}
            </span>
            {webhook.has_secret && (
              <span className="px-2 py-0.5 text-xs font-medium rounded-full bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400">
                Signed
              </span>
            )}
          </div>
          <div className="mt-2 flex items-center gap-2 text-sm text-neutral-500 dark:text-neutral-400">
            <ExternalLink className="h-4 w-4" />
            <code className="bg-neutral-100 dark:bg-neutral-700 px-2 py-0.5 rounded text-xs break-all">
              {webhook.url}
            </code>
          </div>
          <div className="mt-3 flex flex-wrap gap-2">
            {webhook.events.map((event) => (
              <span
                key={event}
                className="px-2 py-1 bg-neutral-100 dark:bg-neutral-700 text-neutral-700 dark:text-neutral-300 text-xs rounded-md"
              >
                {event === '*' ? 'All Events' : event}
              </span>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={onToggle}
            disabled={isToggling}
            className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
            title={webhook.enabled ? 'Disable webhook' : 'Enable webhook'}
          >
            {webhook.enabled ? (
              <ToggleRight className="h-5 w-5 text-green-600" />
            ) : (
              <ToggleLeft className="h-5 w-5" />
            )}
          </button>
          <button
            onClick={onTest}
            disabled={isTesting || !webhook.enabled}
            className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors disabled:opacity-50"
            title="Send test event"
          >
            {isTesting ? (
              <Loader2 className="h-5 w-5 animate-spin" />
            ) : (
              <Play className="h-5 w-5" />
            )}
          </button>
          <button
            onClick={onViewDeliveries}
            className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
            title="View delivery history"
          >
            <History className="h-5 w-5" />
          </button>
          <button
            onClick={onEdit}
            className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
            title="Edit webhook"
          >
            <Edit2 className="h-5 w-5" />
          </button>
          <button
            onClick={onDelete}
            className="p-2 text-red-500 hover:text-red-700 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors"
            title="Delete webhook"
          >
            <Trash2 className="h-5 w-5" />
          </button>
        </div>
      </div>
    </div>
  );
}

// ============ Webhook Modal Component ============

interface WebhookModalProps {
  webhook: TenantWebhook | null;
  onClose: () => void;
  onSave: (data: Schemas['WebhookCreate'] | Partial<Schemas['WebhookCreate']>) => void;
  isLoading: boolean;
}

function WebhookModal({ webhook, onClose, onSave, isLoading }: WebhookModalProps) {
  const [name, setName] = useState(webhook?.name || '');
  const [url, setUrl] = useState(webhook?.url || '');
  const [secret, setSecret] = useState('');
  const [events, setEvents] = useState<WebhookEventType[]>(webhook?.events || ['*']);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);

    if (!name.trim()) {
      setError('Name is required');
      return;
    }
    if (!url.trim()) {
      setError('URL is required');
      return;
    }
    if (events.length === 0) {
      setError('At least one event must be selected');
      return;
    }

    const data: Schemas['WebhookCreate'] | Partial<Schemas['WebhookCreate']> = {
      name: name.trim(),
      url: url.trim(),
      events,
    };

    if (secret.trim()) {
      data.secret = secret.trim();
    }

    onSave(data);
  };

  const toggleEvent = (event: WebhookEventType) => {
    if (event === '*') {
      setEvents(['*']);
    } else {
      const newEvents = events.filter((e) => e !== '*');
      if (newEvents.includes(event)) {
        setEvents(newEvents.filter((e) => e !== event));
      } else {
        setEvents([...newEvents, event]);
      }
    }
  };

  return (
    <Modal onClose={onClose} className="fixed inset-0 z-50 overflow-y-auto">
      <div aria-hidden="true" className="fixed inset-0 bg-black/50" onClick={onClose} />
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-lg w-full">
          <div className="p-6 border-b border-neutral-200 dark:border-neutral-700">
            <ModalTitle as="h2" className="text-xl font-semibold text-neutral-900 dark:text-white">
              {webhook ? 'Edit Webhook' : 'Create Webhook'}
            </ModalTitle>
          </div>

          <Form error={error} onSubmit={handleSubmit} className="p-6 space-y-6">
            {error && (
              <FormError className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg text-sm text-red-700 dark:text-red-400">
                {error}
              </FormError>
            )}

            <div>
              <label
                htmlFor="webhook-name"
                className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-2"
              >
                Name
              </label>
              <input
                id="webhook-name"
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder="e.g., Slack Notifications"
                className="w-full px-4 py-2 border border-neutral-300 dark:bg-neutral-700 dark:border-neutral-600 dark:text-white rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
              />
            </div>

            <div>
              <label
                htmlFor="webhook-url"
                className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-2"
              >
                Webhook URL
              </label>
              <input
                id="webhook-url"
                type="url"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://hooks.example.com/webhook"
                className="w-full px-4 py-2 border border-neutral-300 dark:bg-neutral-700 dark:border-neutral-600 dark:text-white rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
              />
            </div>

            <div>
              <label
                htmlFor="webhook-secret"
                className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-2"
              >
                Secret (optional)
                <span className="text-muted font-normal ml-2">For HMAC signature verification</span>
              </label>
              <input
                id="webhook-secret"
                type="password"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                placeholder={
                  webhook?.has_secret ? '••••••••' : 'Enter a secret (min 16 characters)'
                }
                className="w-full px-4 py-2 border border-neutral-300 dark:bg-neutral-700 dark:border-neutral-600 dark:text-white rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
              />
            </div>

            <div>
              <span className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-3">
                Events
              </span>
              <div className="space-y-2" role="group" aria-label="Webhook events">
                {WEBHOOK_EVENTS.map((eventType) => (
                  <label
                    key={eventType.value}
                    className="flex items-start gap-3 p-3 border border-neutral-200 dark:border-neutral-700 rounded-lg cursor-pointer hover:bg-neutral-50 dark:hover:bg-neutral-800"
                  >
                    <input
                      type="checkbox"
                      checked={
                        events.includes(eventType.value) ||
                        (eventType.value !== '*' && events.includes('*'))
                      }
                      onChange={() => toggleEvent(eventType.value)}
                      disabled={eventType.value !== '*' && events.includes('*')}
                      className="mt-0.5 h-4 w-4 text-primary-600 border-neutral-300 dark:border-neutral-600 rounded focus:ring-primary-500"
                      aria-label={eventType.label}
                    />
                    <div>
                      <div className="font-medium text-neutral-900 dark:text-white">
                        {eventType.label}
                      </div>
                      <div className="text-sm text-neutral-500 dark:text-neutral-400">
                        {eventType.description}
                      </div>
                    </div>
                  </label>
                ))}
              </div>
            </div>

            <div className="flex items-center justify-end gap-3 pt-4 border-t border-neutral-200 dark:border-neutral-700">
              <button
                type="button"
                onClick={onClose}
                className="px-4 py-2 text-neutral-700 dark:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors font-medium"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={isLoading}
                className="inline-flex items-center gap-2 px-6 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors font-medium disabled:opacity-50"
              >
                {isLoading && <Loader2 className="h-4 w-4 animate-spin" />}
                {webhook ? 'Save Changes' : 'Create Webhook'}
              </button>
            </div>
          </Form>
        </div>
      </div>
    </Modal>
  );
}

// ============ Deliveries Modal Component ============

interface DeliveriesModalProps {
  tenantId: string;
  webhookId: string;
  onClose: () => void;
}

function DeliveriesModal({ tenantId, webhookId, onClose }: DeliveriesModalProps) {
  const queryClient = useQueryClient();

  const { data, isLoading, refetch } = useQuery<WebhookDeliveryListResponse>({
    queryKey: ['webhook-deliveries', tenantId, webhookId],
    queryFn: () => apiService.getWebhookDeliveries(tenantId, webhookId),
  });

  const retryMutation = useMutation({
    mutationFn: (deliveryId: string) =>
      apiService.retryWebhookDelivery(tenantId, webhookId, deliveryId),
    onSuccess: () =>
      queryClient.invalidateQueries({
        queryKey: ['webhook-deliveries', tenantId, webhookId],
      }),
  });

  return (
    <Modal onClose={onClose} className="fixed inset-0 z-50 overflow-y-auto">
      <div aria-hidden="true" className="fixed inset-0 bg-black/50" onClick={onClose} />
      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-4xl w-full max-h-[80vh] overflow-hidden">
          <div className="p-6 border-b border-neutral-200 dark:border-neutral-700 flex items-center justify-between">
            <ModalTitle as="h2" className="text-xl font-semibold text-neutral-900 dark:text-white">
              Delivery History
            </ModalTitle>
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => refetch()}
                className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg"
                aria-label="Refresh"
              >
                <RefreshCw className="h-5 w-5" aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={onClose}
                className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg"
                aria-label="Close"
              >
                &times;
              </button>
            </div>
          </div>

          <div className="p-6 overflow-y-auto max-h-[60vh]">
            {isLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-8 w-8 animate-spin text-primary-600" />
              </div>
            ) : data?.items.length === 0 ? (
              <div className="text-center py-12 text-neutral-500 dark:text-neutral-400">
                No deliveries yet
              </div>
            ) : (
              <div className="space-y-4">
                {data?.items.map((delivery) => (
                  <DeliveryRow
                    key={delivery.id}
                    delivery={delivery}
                    onRetry={() => retryMutation.mutate(delivery.id)}
                    isRetrying={retryMutation.isPending}
                  />
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}

// ============ Delivery Row Component ============

interface DeliveryRowProps {
  delivery: WebhookDelivery;
  onRetry: () => void;
  isRetrying: boolean;
}

function DeliveryRow({ delivery, onRetry, isRetrying }: DeliveryRowProps) {
  const [expanded, setExpanded] = useState(false);
  const status = statusConfig[delivery.status] || statusConfig.pending;
  const StatusIcon = status.icon;

  return (
    <div className="border border-neutral-200 dark:border-neutral-700 rounded-lg">
      <div
        className="p-4 flex items-center justify-between cursor-pointer hover:bg-neutral-50 dark:hover:bg-neutral-800"
        onClick={() => setExpanded(!expanded)}
        onKeyDown={(e) => e.key === 'Enter' && setExpanded(!expanded)}
        role="button"
        tabIndex={0}
        aria-expanded={expanded}
      >
        <div className="flex items-center gap-4">
          <span className={`p-1.5 rounded-full ${status.color}`}>
            <StatusIcon className="h-4 w-4" aria-hidden="true" />
          </span>
          <div>
            <div className="font-medium text-neutral-900 dark:text-white">
              {delivery.event_type}
            </div>
            <div className="text-sm text-neutral-500 dark:text-neutral-400">
              {new Date(delivery.created_at).toLocaleString()}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-3">
          {delivery.response_status_code && (
            <span className="text-sm text-neutral-500 dark:text-neutral-400">
              HTTP {delivery.response_status_code}
            </span>
          )}
          <span className="text-sm text-neutral-500 dark:text-neutral-400">
            {delivery.attempt_count}/{delivery.max_attempts} attempts
          </span>
          {delivery.status === 'failed' && (
            <button
              onClick={(e) => {
                e.stopPropagation();
                onRetry();
              }}
              disabled={isRetrying}
              className="px-3 py-1 text-sm bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400 rounded hover:bg-blue-200 dark:hover:bg-blue-900/40 disabled:opacity-50"
            >
              Retry
            </button>
          )}
        </div>
      </div>

      {expanded && (
        <div className="border-t border-neutral-200 dark:border-neutral-700 p-4 bg-neutral-50 dark:bg-neutral-900 space-y-4">
          {delivery.error_message && (
            <div>
              <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
                Error
              </span>
              <div className="mt-1 text-sm text-red-600">{delivery.error_message}</div>
            </div>
          )}
          <div>
            <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
              Payload
            </span>
            <pre className="mt-1 text-xs bg-neutral-900 text-neutral-100 p-3 rounded overflow-x-auto">
              {JSON.stringify(delivery.payload, null, 2)}
            </pre>
          </div>
          {delivery.response_body && (
            <div>
              <span className="text-xs font-medium text-neutral-500 dark:text-neutral-400 uppercase">
                Response
              </span>
              <pre className="mt-1 text-xs bg-neutral-900 text-neutral-100 p-3 rounded overflow-x-auto max-h-40">
                {delivery.response_body}
              </pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default Webhooks;
