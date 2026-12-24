import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
/**
 * Application Detail Page
 *
 * Displays and manages a single consumer application.
 */

import { useState } from 'react';
import { useParams, Link, useNavigate } from 'react-router-dom';
import {
  ArrowLeft,
  AppWindow,
  Settings,
  CreditCard,
  Trash2,
  Loader2,
  AlertCircle,
  CheckCircle,
  PauseCircle,
  XCircle,
  ExternalLink,
  Clock,
} from 'lucide-react';
import {
  useApplication,
  useDeleteApplication,
  useRegenerateSecret,
} from '../../hooks/useApplications';
import { useApplicationSubscriptions } from '../../hooks/useSubscriptions';
import { CredentialsViewer } from '../../components/apps/CredentialsViewer';
import type { APISubscription } from '../../types';
import { safeHref } from '../../utils/safeHref';

type TabType = 'overview' | 'credentials' | 'subscriptions';

export function ApplicationDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [activeTab, setActiveTab] = useState<TabType>('overview');
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false);
  const [newSecret, setNewSecret] = useState<string | null>(null);

  const { data: application, isLoading, isError, error } = useApplication(id);
  const { data: subscriptions, isLoading: subscriptionsLoading } = useApplicationSubscriptions(id);
  const deleteMutation = useDeleteApplication();
  const regenerateMutation = useRegenerateSecret(id || '');

  const statusConfig = {
    active: {
      icon: CheckCircle,
      color: 'text-green-500',
      bg: 'bg-green-100 dark:bg-green-900/30',
      text: 'text-green-800 dark:text-green-400',
      label: 'Active',
    },
    suspended: {
      icon: PauseCircle,
      color: 'text-amber-500',
      bg: 'bg-amber-100 dark:bg-amber-900/30',
      text: 'text-amber-800 dark:text-amber-400',
      label: 'Suspended',
    },
    deleted: {
      icon: XCircle,
      color: 'text-red-500',
      bg: 'bg-red-100 dark:bg-red-900/30',
      text: 'text-red-800 dark:text-red-400',
      label: 'Deleted',
    },
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      month: 'long',
      day: 'numeric',
      year: 'numeric',
      hour: '2-digit',
      minute: '2-digit',
    });
  };

  const handleDelete = async () => {
    if (id) {
      await deleteMutation.mutateAsync(id);
      navigate('/apps');
    }
  };

  const handleRegenerateSecret = async (): Promise<string | undefined> => {
    if (id) {
      const result = await regenerateMutation.mutateAsync();
      if (result.client_secret) {
        setNewSecret(result.client_secret);
        return result.client_secret;
      }
    }
    return undefined;
  };

  // Loading state
  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="text-center">
          <Loader2 className="h-8 w-8 text-primary-600 animate-spin mx-auto mb-4" />
          <p className="text-neutral-500 dark:text-neutral-400">Loading application...</p>
        </div>
      </div>
    );
  }

  // Error state
  if (isError || !application) {
    return (
      <div className="space-y-6">
        <Link
          to="/apps"
          className="inline-flex items-center text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white"
        >
          <ArrowLeft className="h-4 w-4 mr-1" />
          Back to Applications
        </Link>

        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-6">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 text-red-500 mt-0.5" />
            <div>
              <h3 className="font-medium text-red-800 dark:text-red-400">
                Failed to load application
              </h3>
              <p className="text-sm text-red-600 dark:text-red-400 mt-1">
                {(error as Error)?.message || 'The application could not be found.'}
              </p>
              <Link
                to="/apps"
                className="mt-3 inline-block px-4 py-2 bg-red-100 text-red-700 rounded-lg hover:bg-red-200 text-sm font-medium transition-colors"
              >
                Return to Applications
              </Link>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const status =
    statusConfig[application.status as keyof typeof statusConfig] || statusConfig.active;
  const StatusIcon = status.icon;

  const tabs: { id: TabType; label: string; icon: React.ComponentType<{ className?: string }> }[] =
    [
      { id: 'overview', label: 'Overview', icon: AppWindow },
      { id: 'credentials', label: 'Credentials', icon: Settings },
      { id: 'subscriptions', label: 'Subscriptions', icon: CreditCard },
    ];

  return (
    <div className="space-y-6">
      {/* Back link */}
      <Link
        to="/apps"
        className="inline-flex items-center text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white"
      >
        <ArrowLeft className="h-4 w-4 mr-1" />
        Back to Applications
      </Link>

      {/* Header */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-6">
        <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">
          <div className="flex-1">
            <div className="flex items-center gap-3 mb-2">
              <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">
                {application.name}
              </h1>
              <span
                className={`inline-flex items-center gap-1 px-2 py-1 text-xs font-medium rounded-full ${status.bg} ${status.text}`}
              >
                <StatusIcon className={`h-3 w-3 ${status.color}`} />
                {status.label}
              </span>
            </div>
            <p className="text-neutral-600 dark:text-neutral-400">
              {application.description || 'No description provided'}
            </p>
          </div>

          {/* Actions */}
          <div className="flex items-center gap-2">
            <button
              onClick={() => setShowDeleteConfirm(true)}
              disabled={application.status === 'deleted'}
              className="inline-flex items-center gap-2 px-4 py-2 border border-red-300 text-red-700 rounded-lg hover:bg-red-50 transition-colors disabled:opacity-50 disabled:cursor-not-allowed"
            >
              <Trash2 className="h-4 w-4" />
              Delete
            </button>
          </div>
        </div>

        {/* Metadata */}
        <div className="flex items-center gap-6 mt-6 pt-6 border-t border-neutral-100 dark:border-neutral-700 text-sm text-neutral-500 dark:text-neutral-400">
          <div className="flex items-center gap-1">
            <Clock className="h-4 w-4" />
            Created {formatDate(application.created_at)}
          </div>
          {application.updated_at !== application.created_at && (
            <div>Updated {formatDate(application.updated_at)}</div>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-neutral-200 dark:border-neutral-700">
        <nav className="flex gap-8">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-2 py-3 border-b-2 text-sm font-medium transition-colors ${
                  activeTab === tab.id
                    ? 'border-primary-500 text-primary-600'
                    : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 hover:border-neutral-300 dark:hover:border-neutral-600'
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
                {tab.id === 'subscriptions' && subscriptions && (
                  <span className="ml-1 px-2 py-0.5 text-xs bg-neutral-100 dark:bg-neutral-700 rounded-full">
                    {subscriptions.length}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Tab Content */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700">
        {/* Overview Tab */}
        {activeTab === 'overview' && (
          <div className="p-6 space-y-6">
            <div>
              <h3 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
                Application Details
              </h3>
              <dl className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div>
                  <dt className="text-sm font-medium text-neutral-500 dark:text-neutral-400">
                    Client ID
                  </dt>
                  <dd className="mt-1 text-sm text-neutral-900 dark:text-white font-mono">
                    {application.client_id}
                  </dd>
                </div>
                <div>
                  <dt className="text-sm font-medium text-neutral-500 dark:text-neutral-400">
                    Status
                  </dt>
                  <dd className="mt-1">
                    <span
                      className={`inline-flex items-center gap-1 px-2 py-1 text-xs font-medium rounded-full ${status.bg} ${status.text}`}
                    >
                      <StatusIcon className={`h-3 w-3 ${status.color}`} />
                      {status.label}
                    </span>
                  </dd>
                </div>
                <div className="md:col-span-2">
                  <dt className="text-sm font-medium text-neutral-500 dark:text-neutral-400">
                    Description
                  </dt>
                  <dd className="mt-1 text-sm text-neutral-900 dark:text-white">
                    {application.description || 'No description provided'}
                  </dd>
                </div>
              </dl>
            </div>

            {/* Callback URLs */}
            {application.redirect_uris && application.redirect_uris.length > 0 && (
              <div>
                <h3 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
                  Callback URLs
                </h3>
                <ul className="space-y-2">
                  {application.redirect_uris.map((url, index) => (
                    <li key={index} className="flex items-center gap-2 text-sm">
                      <ExternalLink className="h-4 w-4 text-muted" />
                      {safeHref(url) ? (
                        <a
                          href={safeHref(url)}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-primary-600 hover:text-primary-700 hover:underline font-mono"
                        >
                          {url}
                        </a>
                      ) : (
                        <span className="font-mono">{url}</span>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {/* Credentials Tab */}
        {activeTab === 'credentials' && (
          <div className="p-6">
            <h3 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
              API Credentials
            </h3>
            <p className="text-sm text-neutral-600 dark:text-neutral-400 mb-6">
              Use these credentials to authenticate your application with our APIs.
            </p>
            <CredentialsViewer
              clientId={application.client_id ?? ''}
              clientSecret={newSecret}
              onRegenerateSecret={handleRegenerateSecret}
              isRegenerating={regenerateMutation.isPending}
            />
          </div>
        )}

        {/* Subscriptions Tab */}
        {activeTab === 'subscriptions' && (
          <div className="p-6">
            <div className="flex items-center justify-between mb-6">
              <div>
                <h3 className="text-lg font-semibold text-neutral-900 dark:text-white">
                  API Subscriptions
                </h3>
                <p className="text-sm text-neutral-600 dark:text-neutral-400 mt-1">
                  APIs this application is subscribed to
                </p>
              </div>
              <Link
                to="/apis"
                className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors text-sm"
              >
                Browse APIs
              </Link>
            </div>

            {subscriptionsLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-6 w-6 text-primary-600 animate-spin" />
              </div>
            ) : subscriptions && subscriptions.length > 0 ? (
              <div className="divide-y divide-neutral-200 dark:divide-neutral-700">
                {subscriptions.map((sub: APISubscription) => (
                  <div key={sub.id} className="py-4 flex items-center justify-between">
                    <div>
                      <Link
                        to={`/apis/${sub.apiId}`}
                        className="font-medium text-neutral-900 dark:text-white hover:text-primary-600"
                      >
                        {sub.api?.name || sub.apiId}
                      </Link>
                      <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
                        Subscribed on {formatDate(sub.createdAt)}
                      </p>
                    </div>
                    <span
                      className={`px-2 py-1 text-xs font-medium rounded-full ${
                        sub.status === 'active'
                          ? 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-400'
                          : sub.status === 'pending'
                            ? 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400'
                            : 'bg-neutral-100 dark:bg-neutral-700 text-neutral-800 dark:text-neutral-200'
                      }`}
                    >
                      {sub.status}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="text-center py-12">
                <CreditCard className="h-8 w-8 text-neutral-300 dark:text-neutral-600 mx-auto mb-3" />
                <p className="text-neutral-500 dark:text-neutral-400">No subscriptions yet</p>
                <p className="text-sm text-muted mt-1">
                  Browse the API catalog to subscribe to APIs
                </p>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Delete Confirmation Modal */}
      {showDeleteConfirm && (
        <Modal
          onClose={() => setShowDeleteConfirm(false)}
          closeDisabled={deleteMutation.isPending}
          className="fixed inset-0 z-50 overflow-y-auto"
        >
          <div
            aria-hidden="true"
            className="fixed inset-0 bg-black/50"
            onClick={() => setShowDeleteConfirm(false)}
          />
          <div className="flex min-h-full items-center justify-center p-4">
            <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-md w-full p-6">
              <div className="flex items-start gap-4">
                <div className="p-3 bg-red-100 dark:bg-red-900/30 rounded-full">
                  <Trash2 className="h-6 w-6 text-red-600" />
                </div>
                <div>
                  <ModalTitle
                    as="h3"
                    className="text-lg font-semibold text-neutral-900 dark:text-white"
                  >
                    Delete Application
                  </ModalTitle>
                  <p className="text-sm text-neutral-600 dark:text-neutral-400 mt-2">
                    Are you sure you want to delete "{application.name}"? This action cannot be
                    undone and will revoke all credentials.
                  </p>
                </div>
              </div>
              <div className="flex justify-end gap-3 mt-6">
                <button
                  type="button"
                  onClick={() => setShowDeleteConfirm(false)}
                  disabled={deleteMutation.isPending}
                  className="px-4 py-2 text-sm font-medium text-neutral-700 dark:text-neutral-300 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors disabled:opacity-50"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleDelete}
                  disabled={deleteMutation.isPending}
                  className="inline-flex items-center gap-2 px-4 py-2 bg-red-600 text-white text-sm font-medium rounded-lg hover:bg-red-700 transition-colors disabled:opacity-50"
                >
                  {deleteMutation.isPending ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" />
                      Deleting...
                    </>
                  ) : (
                    'Delete Application'
                  )}
                </button>
              </div>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}

export default ApplicationDetail;
