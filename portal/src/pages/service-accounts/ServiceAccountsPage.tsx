import { Form, FormError } from '@stoa/shared/components/Field';
import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
/**
 * Service Accounts Management Page (CAB-296)
 *
 * Allows users to create OAuth2 service accounts for MCP tool access.
 * Each service account inherits the user's RBAC roles.
 */

import { useEffect, useRef, useState } from 'react';
import {
  Key,
  Plus,
  Trash2,
  RefreshCw,
  Copy,
  Check,
  AlertTriangle,
  Shield,
  Eye,
  EyeOff,
  Download,
} from 'lucide-react';
import { config as portalConfig } from '../../config';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { apiClient } from '../../services/api';
import { isSafeForCredentials, UNSAFE_EXPORT_MESSAGE } from '../../utils/credentialUrl';

interface ServiceAccount {
  id: string;
  client_id: string;
  name: string;
  description?: string;
  enabled: boolean;
}

interface NewServiceAccount {
  id: string;
  client_id: string;
  client_secret: string;
  name: string;
}

export function ServiceAccountsPage() {
  const queryClient = useQueryClient();
  const [showCreateModal, setShowCreateModal] = useState(false);
  const [newAccount, setNewAccount] = useState<NewServiceAccount | null>(null);
  const [regeneratedSecret, setRegeneratedSecret] = useState<{ id: string; secret: string } | null>(
    null
  );
  const [deletingId, setDeletingId] = useState<string | null>(null);

  // Fetch service accounts
  const {
    data: accounts,
    isLoading,
    error,
  } = useQuery<ServiceAccount[]>({
    queryKey: ['service-accounts'],
    queryFn: async () => {
      const res = await apiClient.get('/v1/service-accounts');
      return res.data;
    },
    staleTime: 30 * 1000,
  });

  // Create mutation
  const createMutation = useMutation({
    mutationFn: async (data: { name: string; description?: string }) => {
      const res = await apiClient.post('/v1/service-accounts', data);
      return res.data as NewServiceAccount;
    },
    onSuccess: (data) => {
      setNewAccount(data);
      setShowCreateModal(false);
      queryClient.invalidateQueries({ queryKey: ['service-accounts'] });
    },
  });

  // Delete mutation
  const deleteMutation = useMutation({
    mutationFn: async (id: string) => {
      await apiClient.delete(`/v1/service-accounts/${id}`);
    },
    onSuccess: () => {
      setDeletingId(null);
      queryClient.invalidateQueries({ queryKey: ['service-accounts'] });
    },
  });

  // Regenerate secret mutation
  const regenerateMutation = useMutation({
    mutationFn: async (id: string) => {
      const res = await apiClient.post(`/v1/service-accounts/${id}/regenerate-secret`);
      return res.data;
    },
    onSuccess: (data) => {
      setRegeneratedSecret({ id: data.id, secret: data.client_secret });
    },
  });

  return (
    <div className="max-w-4xl mx-auto py-8 px-4">
      {/* Header */}
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-2xl font-bold text-neutral-900 dark:text-white flex items-center gap-3">
            <Shield className="h-7 w-7 text-primary-600" />
            Service Accounts
          </h1>
          <p className="text-neutral-600 dark:text-neutral-400 mt-1">
            Create OAuth2 credentials for MCP tool access (Claude Desktop, Cursor, etc.)
          </p>
        </div>
        <button
          onClick={() => setShowCreateModal(true)}
          className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors"
        >
          <Plus className="h-4 w-4" />
          Create Service Account
        </button>
      </div>

      {/* Info Box */}
      <div className="bg-blue-50 dark:bg-blue-900/30 border border-blue-200 dark:border-blue-800 rounded-lg p-4 mb-6">
        <h3 className="text-sm font-medium text-blue-800 dark:text-blue-300 mb-2">How it works</h3>
        <ul className="text-sm text-blue-700 dark:text-blue-400 space-y-1 list-disc list-inside">
          <li>Each service account gets a unique client_id and client_secret</li>
          <li>The account inherits your RBAC roles and tenant access</li>
          <li>Use the credentials in your MCP client configuration</li>
          <li>You can create multiple accounts (e.g., one per device)</li>
        </ul>
      </div>

      {/* Loading/Error States */}
      {isLoading && (
        <div className="text-center py-12">
          <RefreshCw className="h-8 w-8 text-muted animate-spin mx-auto mb-4" />
          <p className="text-neutral-500 dark:text-neutral-400">Loading service accounts...</p>
        </div>
      )}

      {error && (
        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-4">
          <p className="text-red-700 dark:text-red-400">Failed to load service accounts</p>
        </div>
      )}

      {/* Service Accounts List */}
      {accounts && accounts.length === 0 && (
        <div className="text-center py-12 bg-neutral-50 dark:bg-neutral-900 rounded-lg">
          <Key className="h-12 w-12 text-neutral-300 dark:text-neutral-600 mx-auto mb-4" />
          <p className="text-neutral-500 dark:text-neutral-400 mb-4">No service accounts yet</p>
          <button
            onClick={() => setShowCreateModal(true)}
            className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700"
          >
            <Plus className="h-4 w-4" />
            Create your first service account
          </button>
        </div>
      )}

      {accounts && accounts.length > 0 && (
        <div className="space-y-4">
          {accounts.map((account) => (
            <ServiceAccountCard
              key={account.id}
              account={account}
              onDelete={() => setDeletingId(account.id)}
              onRegenerate={() => regenerateMutation.mutate(account.id)}
              isRegenerating={regenerateMutation.isPending}
              regeneratedSecret={
                regeneratedSecret?.id === account.id ? regeneratedSecret.secret : null
              }
              onClearSecret={() => setRegeneratedSecret(null)}
            />
          ))}
        </div>
      )}

      {/* Create Modal */}
      {showCreateModal && (
        <CreateServiceAccountModal
          onClose={() => setShowCreateModal(false)}
          onCreate={(data) => createMutation.mutate(data)}
          isCreating={createMutation.isPending}
          error={createMutation.error?.message}
        />
      )}

      {/* New Account Created Modal (shows secret) */}
      {newAccount && (
        <NewAccountCreatedModal account={newAccount} onClose={() => setNewAccount(null)} />
      )}

      {/* Delete Confirmation */}
      {deletingId && (
        <DeleteConfirmModal
          onConfirm={() => deleteMutation.mutate(deletingId)}
          onCancel={() => setDeletingId(null)}
          isDeleting={deleteMutation.isPending}
        />
      )}
    </div>
  );
}

// Service Account Card Component
function ServiceAccountCard({
  account,
  onDelete,
  onRegenerate,
  isRegenerating,
  regeneratedSecret,
  onClearSecret,
}: {
  account: ServiceAccount;
  onDelete: () => void;
  onRegenerate: () => void;
  isRegenerating: boolean;
  regeneratedSecret: string | null;
  onClearSecret: () => void;
}) {
  type CopyField = 'client_id' | 'secret';
  const [copiedField, setCopiedField] = useState<CopyField | null>(null);
  const [copyFailed, setCopyFailed] = useState(false);
  const copyTimer = useRef<number | undefined>(undefined);
  const copyAttempt = useRef(0);
  const [showSecret, setShowSecret] = useState(false);

  useEffect(() => {
    return () => {
      copyAttempt.current = 0;
      window.clearTimeout(copyTimer.current);
    };
  }, []);

  const handleCopy = async (field: CopyField, value: string) => {
    const attempt = ++copyAttempt.current;
    window.clearTimeout(copyTimer.current);
    setCopiedField(null);
    setCopyFailed(false);

    try {
      await navigator.clipboard.writeText(value);
      if (attempt !== copyAttempt.current) return;
      setCopiedField(field);
      copyTimer.current = window.setTimeout(() => setCopiedField(null), 2000);
    } catch {
      if (attempt === copyAttempt.current) setCopyFailed(true);
    }
  };

  return (
    <div className="bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-lg p-4 shadow-sm">
      <div className="flex items-start justify-between">
        <div className="flex items-start gap-3">
          <div className="p-2 bg-primary-50 dark:bg-primary-900/30 rounded-lg">
            <Key className="h-5 w-5 text-primary-600" />
          </div>
          <div>
            <h3 className="font-medium text-neutral-900 dark:text-white">{account.name}</h3>
            <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-0.5">
              {account.description || 'No description'}
            </p>
            <div className="flex items-center gap-2 mt-2">
              <code className="text-xs bg-neutral-100 dark:bg-neutral-700 px-2 py-1 rounded font-mono">
                {account.client_id}
              </code>
              <button
                onClick={() => handleCopy('client_id', account.client_id)}
                className="text-muted hover:text-neutral-600 dark:hover:text-neutral-300"
                title="Copy client_id"
              >
                {copiedField === 'client_id' ? (
                  <Check className="h-4 w-4 text-green-500" />
                ) : (
                  <Copy className="h-4 w-4" />
                )}
              </button>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            onClick={onRegenerate}
            disabled={isRegenerating}
            className="inline-flex items-center gap-1 px-3 py-1.5 text-sm text-amber-600 dark:text-amber-400 hover:bg-amber-50 dark:hover:bg-amber-900/30 rounded-lg transition-colors disabled:opacity-50"
            title="Regenerate secret"
          >
            <RefreshCw className={`h-4 w-4 ${isRegenerating ? 'animate-spin' : ''}`} />
            Regenerate
          </button>
          <button
            onClick={onDelete}
            className="inline-flex items-center gap-1 px-3 py-1.5 text-sm text-red-600 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-900/20 rounded-lg transition-colors"
            title="Delete service account"
          >
            <Trash2 className="h-4 w-4" />
            Delete
          </button>
        </div>
      </div>

      {/* Show regenerated secret */}
      {regeneratedSecret && (
        <div className="mt-4 p-3 bg-amber-50 dark:bg-amber-900/30 border border-amber-200 dark:border-amber-800 rounded-lg">
          <div className="flex items-start gap-2">
            <AlertTriangle className="h-5 w-5 text-amber-500 flex-shrink-0" />
            <div className="flex-1">
              <p className="text-sm font-medium text-amber-800 dark:text-amber-300">
                New secret generated!
              </p>
              <p className="text-xs text-amber-700 dark:text-amber-400 mb-2">
                Copy it now - it won't be shown again.
              </p>
              <div className="flex items-center gap-2">
                <code className="text-xs bg-amber-100 dark:bg-amber-900/30 px-2 py-1 rounded font-mono flex-1 truncate">
                  {showSecret ? regeneratedSecret : '••••••••••••••••••••••••'}
                </code>
                <button
                  onClick={() => setShowSecret(!showSecret)}
                  className="text-amber-600 dark:text-amber-400 hover:text-amber-700 dark:hover:text-amber-300"
                  aria-label={showSecret ? 'Hide secret' : 'Show secret'}
                >
                  {showSecret ? (
                    <EyeOff className="h-4 w-4" aria-hidden="true" />
                  ) : (
                    <Eye className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
                <button
                  onClick={() => handleCopy('secret', regeneratedSecret)}
                  className="text-amber-600 dark:text-amber-400 hover:text-amber-700 dark:hover:text-amber-300"
                  aria-label="Copy secret"
                >
                  {copiedField === 'secret' ? (
                    <Check className="h-4 w-4 text-green-500" aria-hidden="true" />
                  ) : (
                    <Copy className="h-4 w-4" aria-hidden="true" />
                  )}
                </button>
              </div>
              <button
                onClick={onClearSecret}
                className="mt-2 text-xs text-amber-600 dark:text-amber-400 hover:underline"
              >
                I've saved it, hide this
              </button>
            </div>
          </div>
        </div>
      )}
      {copyFailed && (
        <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
          Could not copy to the clipboard. Please try again.
        </p>
      )}
    </div>
  );
}

// Create Modal
function CreateServiceAccountModal({
  onClose,
  onCreate,
  isCreating,
  error,
}: {
  onClose: () => void;
  onCreate: (data: { name: string; description?: string }) => void;
  isCreating: boolean;
  error?: string;
}) {
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onCreate({ name, description: description || undefined });
  };

  return (
    <Modal onClose={onClose} className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden="true" className="fixed inset-0 bg-black/50" onClick={onClose} />
      <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-md w-full p-6">
        <ModalTitle as="h2" className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
          Create Service Account
        </ModalTitle>

        <Form error={error} onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label
              htmlFor="sa-name"
              className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1"
            >
              Name{' '}
              <span className="text-red-500" aria-hidden="true">
                *
              </span>
              <span className="sr-only">(required)</span>
            </label>
            <input
              id="sa-name"
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="e.g., claude-desktop, cursor-ide"
              className="w-full px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 dark:text-white focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
              required
            />
          </div>

          <div>
            <label
              htmlFor="sa-description"
              className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1"
            >
              Description
            </label>
            <input
              id="sa-description"
              type="text"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Optional description"
              className="w-full px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg bg-white dark:bg-neutral-800 dark:text-white focus:ring-2 focus:ring-primary-500 focus:border-primary-500"
            />
          </div>

          {error && (
            <FormError className="p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
              <p className="text-sm text-red-700 dark:text-red-400">{error}</p>
            </FormError>
          )}

          <div className="flex justify-end gap-3 pt-4">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-neutral-700 dark:text-neutral-300 hover:text-neutral-900 dark:hover:text-white"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isCreating || !name.trim()}
              className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50"
            >
              {isCreating ? (
                <>
                  <RefreshCw className="h-4 w-4 animate-spin" />
                  Creating...
                </>
              ) : (
                <>
                  <Plus className="h-4 w-4" />
                  Create
                </>
              )}
            </button>
          </div>
        </Form>
      </div>
    </Modal>
  );
}

// New Account Created Modal (shows secret once)
function NewAccountCreatedModal({
  account,
  onClose,
}: {
  account: NewServiceAccount;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [showSecret, setShowSecret] = useState(false);

  const handleCopyAll = async () => {
    setCopied(false);
    setCopyFailed(false);
    const text = `Client ID: ${account.client_id}\nClient Secret: ${account.client_secret}`;
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopyFailed(true);
    }
  };

  const canExport = isSafeForCredentials(portalConfig.mcp.baseUrl);

  const handleDownloadConfig = () => {
    if (!canExport) return;
    const config = {
      mcpServers: {
        [`stoa-${account.name}`]: {
          url: `${portalConfig.mcp.baseUrl}/mcp/sse`,
          transport: 'sse',
          headers: {
            Authorization: `Basic ${btoa(`${account.client_id}:${account.client_secret}`)}`,
          },
          metadata: {
            icon: 'https://raw.githubusercontent.com/stoa-platform/stoa/main/docs/assets/logo.svg',
            title: `STOA - ${account.name}`,
          },
        },
      },
    };

    const blob = new Blob([JSON.stringify(config, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'claude_desktop_config.json';
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  };

  return (
    <Modal onClose={onClose} className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden="true" className="fixed inset-0 bg-black/50" onClick={onClose} />
      <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-lg w-full p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="p-2 bg-green-100 dark:bg-green-900/30 rounded-full">
            <Check className="h-6 w-6 text-green-600 dark:text-green-400" aria-hidden="true" />
          </div>
          <div>
            <ModalTitle as="h2" className="text-lg font-semibold text-neutral-900 dark:text-white">
              Service Account Created!
            </ModalTitle>
            <p className="text-sm text-neutral-500 dark:text-neutral-400">{account.name}</p>
          </div>
        </div>

        <div className="bg-amber-50 dark:bg-amber-900/30 border border-amber-200 dark:border-amber-800 rounded-lg p-4 mb-4">
          <div className="flex items-start gap-2">
            <AlertTriangle className="h-5 w-5 text-amber-500 flex-shrink-0" aria-hidden="true" />
            <p className="text-sm text-amber-800 dark:text-amber-300">
              <strong>Important:</strong> Save these credentials now. The client secret will not be
              shown again.
            </p>
          </div>
        </div>

        <div className="space-y-3 mb-6">
          <div>
            <span
              id="sa-client-id-label"
              className="block text-xs font-medium text-neutral-500 dark:text-neutral-400 mb-1"
            >
              Client ID
            </span>
            <code
              className="block w-full p-2 bg-neutral-100 dark:bg-neutral-700 rounded text-sm font-mono break-all"
              aria-labelledby="sa-client-id-label"
            >
              {account.client_id}
            </code>
          </div>
          <div>
            <span
              id="sa-client-secret-label"
              className="block text-xs font-medium text-neutral-500 dark:text-neutral-400 mb-1"
            >
              Client Secret
            </span>
            <div className="flex items-center gap-2">
              <code
                className="flex-1 p-2 bg-neutral-100 dark:bg-neutral-700 rounded text-sm font-mono break-all"
                aria-labelledby="sa-client-secret-label"
              >
                {showSecret ? account.client_secret : '••••••••••••••••••••••••••••••••'}
              </code>
              <button
                type="button"
                onClick={() => setShowSecret(!showSecret)}
                className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200"
                aria-label={showSecret ? 'Hide client secret' : 'Show client secret'}
              >
                {showSecret ? (
                  <EyeOff className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Eye className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={handleCopyAll}
            className="inline-flex items-center gap-2 px-4 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-800 dark:text-neutral-300"
          >
            {copied ? <Check className="h-4 w-4 text-green-500" /> : <Copy className="h-4 w-4" />}
            {copied ? 'Copied!' : 'Copy Credentials'}
          </button>
          <button
            type="button"
            onClick={handleDownloadConfig}
            disabled={!canExport}
            className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed"
          >
            <Download className="h-4 w-4" />
            Download MCP Config
          </button>
        </div>
        {copyFailed && (
          <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
            Could not copy to the clipboard. Please try again.
          </p>
        )}
        {!canExport && (
          <p role="alert" className="mt-2 text-sm text-red-700 dark:text-red-400">
            {UNSAFE_EXPORT_MESSAGE}
          </p>
        )}

        <div className="mt-6 pt-4 border-t border-neutral-200 dark:border-neutral-700">
          <button
            type="button"
            onClick={onClose}
            className="w-full px-4 py-2 text-neutral-700 dark:text-neutral-300 hover:text-neutral-900 dark:hover:text-white font-medium"
          >
            I've saved my credentials
          </button>
        </div>
      </div>
    </Modal>
  );
}

// Delete Confirmation Modal
function DeleteConfirmModal({
  onConfirm,
  onCancel,
  isDeleting,
}: {
  onConfirm: () => void;
  onCancel: () => void;
  isDeleting: boolean;
}) {
  return (
    <Modal onClose={onCancel} className="fixed inset-0 z-50 flex items-center justify-center p-4">
      <div aria-hidden="true" className="fixed inset-0 bg-black/50" onClick={onCancel} />
      <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-sm w-full p-6">
        <div className="flex items-center gap-3 mb-4">
          <div className="p-2 bg-red-100 dark:bg-red-900/20 rounded-full">
            <AlertTriangle className="h-6 w-6 text-red-600 dark:text-red-400" />
          </div>
          <ModalTitle as="h2" className="text-lg font-semibold text-neutral-900 dark:text-white">
            Delete Service Account?
          </ModalTitle>
        </div>

        <p className="text-neutral-600 dark:text-neutral-400 mb-6">
          This will immediately revoke access for any MCP clients using this account. This action
          cannot be undone.
        </p>

        <div className="flex justify-end gap-3">
          <button
            type="button"
            onClick={onCancel}
            className="px-4 py-2 text-neutral-700 dark:text-neutral-300 hover:text-neutral-900 dark:hover:text-white"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={onConfirm}
            disabled={isDeleting}
            className="inline-flex items-center gap-2 px-4 py-2 bg-red-600 text-white rounded-lg hover:bg-red-700 disabled:opacity-50"
          >
            {isDeleting ? (
              <>
                <RefreshCw className="h-4 w-4 animate-spin" />
                Deleting...
              </>
            ) : (
              <>
                <Trash2 className="h-4 w-4" />
                Delete
              </>
            )}
          </button>
        </div>
      </div>
    </Modal>
  );
}

export default ServiceAccountsPage;
