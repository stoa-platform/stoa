import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
/**
 * API Detail Page
 *
 * Displays detailed information about an API including its OpenAPI spec,
 * endpoints, and subscription options.
 */

import { useState } from 'react';
import { useNavigate, useParams, Link } from 'react-router-dom';
import {
  ArrowLeft,
  BookOpen,
  Tag,
  Clock,
  ExternalLink,
  Code2,
  PlayCircle,
  FileJson,
  Loader2,
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Copy,
  Check,
  CreditCard,
  CheckCircle2,
  Circle,
} from 'lucide-react';
import { useAPI, useOpenAPISpec } from '../../hooks/useAPIs';
import { useSubscribe, type SubscribeToAPIResponse } from '../../hooks/useSubscriptions';
import { SubscribeModal, SubscribeFormData } from '../../components/subscriptions/SubscribeModal';
import {
  SubscribeWithPlanModal,
  type SubscribeWithPlanFormData,
} from '../../components/consumers/SubscribeWithPlanModal';
import { config } from '../../config';
import { ChatCompletionsEnrichment } from '../../components/apis/ChatCompletionsEnrichment';
import { ApiToolTrial } from '../../components/apis/ApiToolTrial';
import { useAuth } from '../../contexts/AuthContext';
import { OpenAPISummary } from '../../components/apis/OpenAPISummary';
import {
  CHAT_COMPLETIONS_API_NAME,
  PLANS as CHAT_COMPLETIONS_PLANS,
} from '../../data/chatCompletionsConfig';
import type { CustomPlan } from '../../components/subscriptions/SubscribeModal';
import type { APIEndpoint } from '../../types';
import { safeHref } from '../../utils/safeHref';

/** Map Chat Completions plans to the SubscribeModal custom plan format. */
const chatCompletionsCustomPlans: CustomPlan[] = CHAT_COMPLETIONS_PLANS.map((p) => ({
  slug: p.slug,
  name: p.name,
  description: p.description,
  features: [
    `${p.tokensPerMinute.toLocaleString()} tokens/min`,
    `${p.requestsPerMinute} req/min`,
    `Namespace: ${p.namespace}`,
  ],
}));

type TabType = 'overview' | 'endpoints' | 'openapi' | 'tools';

const methodColors: Record<string, string> = {
  GET: 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-400',
  POST: 'bg-blue-100 dark:bg-blue-900/30 text-blue-800 dark:text-blue-400',
  PUT: 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400',
  PATCH: 'bg-orange-100 dark:bg-orange-900/30 text-orange-800 dark:text-orange-400',
  DELETE: 'bg-red-100 dark:bg-red-900/30 text-red-800 dark:text-red-400',
};

export function APIDetail() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const [showRaw, setShowRaw] = useState(false);
  const [activeTab, setActiveTab] = useState<TabType>('overview');
  const [expandedEndpoints, setExpandedEndpoints] = useState<Set<string>>(new Set());
  const [copiedSpec, setCopiedSpec] = useState(false);
  const [copySpecFailed, setCopySpecFailed] = useState(false);
  const [isSubscribeModalOpen, setIsSubscribeModalOpen] = useState(false);
  const [subscribeError, setSubscribeError] = useState<string | null>(null);
  const [subscriptionResult, setSubscriptionResult] = useState<SubscribeToAPIResponse | null>(null);
  const [preselectedPlan, setPreselectedPlan] = useState<string | undefined>(undefined);

  const { data: api, isLoading, isError, error } = useAPI(id);
  const { data: openApiSpec, isLoading: specLoading } = useOpenAPISpec(id);
  const subscribeMutation = useSubscribe();
  const { hasScope } = useAuth();
  const canTryTools =
    config.features.enableMCPTools &&
    config.features.enableAPITesting &&
    hasScope('stoa:tools:execute');
  const authType =
    api?.authType ||
    (api?.tags?.some((tag) => ['api-key', 'apikey'].includes(tag.toLowerCase()))
      ? 'API Key'
      : null);

  const handleSubscribe = async (data: SubscribeFormData) => {
    setSubscribeError(null);
    if (!api) {
      setSubscribeError('API not loaded');
      return;
    }
    try {
      const result = await subscribeMutation.mutateAsync({
        applicationId: data.applicationId,
        applicationName: data.applicationName,
        apiId: data.apiId,
        apiName: api.name,
        apiVersion: api.version,
        tenantId: api.tenantId || 'default',
        planName: data.plan,
      });
      setSubscriptionResult(result);
      setIsSubscribeModalOpen(false);
    } catch (err) {
      setSubscribeError((err as Error)?.message || 'Failed to subscribe to API');
    }
  };

  const handleSubscribeWithPlan = async (data: SubscribeWithPlanFormData) => {
    setSubscribeError(null);
    if (!api) {
      setSubscribeError('API not loaded');
      return;
    }
    try {
      const result = await subscribeMutation.mutateAsync({
        applicationId: data.applicationId,
        applicationName: data.applicationName,
        apiId: data.apiId,
        apiName: api.name,
        apiVersion: api.version,
        tenantId: api.tenantId || 'default',
        planId: data.planId,
        planName: data.planName,
      });
      setSubscriptionResult(result);
      setIsSubscribeModalOpen(false);
    } catch (err) {
      setSubscribeError((err as Error)?.message || 'Failed to subscribe to API');
    }
  };

  const statusColors = {
    published: 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-400',
    deprecated: 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400',
    draft: 'bg-neutral-100 dark:bg-neutral-700 text-neutral-800 dark:text-neutral-200',
  };

  const formatDate = (dateString: string) => {
    return new Date(dateString).toLocaleDateString('en-US', {
      month: 'long',
      day: 'numeric',
      year: 'numeric',
    });
  };

  const toggleEndpoint = (endpointId: string) => {
    setExpandedEndpoints((prev) => {
      const next = new Set(prev);
      if (next.has(endpointId)) {
        next.delete(endpointId);
      } else {
        next.add(endpointId);
      }
      return next;
    });
  };

  const copyOpenAPISpec = async () => {
    if (!openApiSpec) return;

    try {
      if (!navigator.clipboard?.writeText) {
        throw new Error('Clipboard unavailable');
      }
      await navigator.clipboard.writeText(JSON.stringify(openApiSpec, null, 2));
      setCopySpecFailed(false);
      setCopiedSpec(true);
      setTimeout(() => setCopiedSpec(false), 2000);
    } catch {
      setCopiedSpec(false);
      setCopySpecFailed(true);
      setShowRaw(true);
    }
  };

  // Loading state
  if (isLoading) {
    return (
      <div className="flex items-center justify-center min-h-[400px]">
        <div className="text-center">
          <Loader2 className="h-8 w-8 text-primary-600 animate-spin mx-auto mb-4" />
          <p className="text-neutral-500 dark:text-neutral-400">Loading API details...</p>
        </div>
      </div>
    );
  }

  // Error state
  if (isError || !api) {
    return (
      <div className="space-y-6">
        <Link
          to="/apis"
          className="inline-flex items-center text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white"
        >
          <ArrowLeft className="h-4 w-4 mr-1" />
          Back to API Catalog
        </Link>

        <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-6">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 text-red-500 dark:text-red-400 mt-0.5" />
            <div>
              <h3 className="font-medium text-red-800 dark:text-red-300">Failed to load API</h3>
              <p className="text-sm text-red-600 dark:text-red-400 mt-1">
                {(error as Error)?.message ||
                  'The API could not be found or you do not have access to it.'}
              </p>
              <Link
                to="/apis"
                className="mt-3 inline-block px-4 py-2 bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-300 rounded-lg hover:bg-red-200 dark:hover:bg-red-900/50 text-sm font-medium transition-colors"
              >
                Return to Catalog
              </Link>
            </div>
          </div>
        </div>
      </div>
    );
  }

  const tabs: { id: TabType; label: string; icon: React.ComponentType<{ className?: string }> }[] =
    [
      { id: 'overview', label: 'Overview', icon: BookOpen },
      { id: 'endpoints', label: 'Endpoints', icon: Code2 },
      { id: 'openapi', label: 'OpenAPI Spec', icon: FileJson },
    ];
  if (canTryTools) tabs.push({ id: 'tools', label: 'Try as a tool', icon: PlayCircle });

  return (
    <div className="space-y-6">
      {/* Back link */}
      <Link
        to="/apis"
        className="inline-flex items-center text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white"
      >
        <ArrowLeft className="h-4 w-4 mr-1" />
        Back to API Catalog
      </Link>

      {/* Header */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-6">
        <div className="flex flex-col lg:flex-row lg:items-start lg:justify-between gap-4">
          <div className="flex-1">
            <div className="flex items-center gap-3 mb-2">
              <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">{api.name}</h1>
              <span
                className={`px-2 py-1 text-xs font-medium rounded-full ${statusColors[api.status]}`}
              >
                {api.status}
              </span>
            </div>
            <p className="text-neutral-500 dark:text-neutral-400 mb-4">Version {api.version}</p>
            <p className="text-neutral-700 dark:text-neutral-300">
              {api.description || 'No description available'}
            </p>

            {/* Tags */}
            <div className="flex flex-wrap gap-2 mt-4">
              {api.category && (
                <span className="inline-flex items-center gap-1 px-3 py-1 bg-primary-50 dark:bg-primary-900/30 text-primary-700 dark:text-primary-400 text-sm rounded-full">
                  <Tag className="h-3 w-3" />
                  {api.category}
                </span>
              )}
              {api.tags?.map((tag) => (
                <span
                  key={tag}
                  className="px-3 py-1 bg-neutral-100 dark:bg-neutral-700 text-neutral-600 dark:text-neutral-300 text-sm rounded-full"
                >
                  {tag}
                </span>
              ))}
            </div>
          </div>

          {authType && <span data-testid="api-auth-type">{authType}</span>}
          {/* Actions */}
          <div className="flex flex-col gap-2">
            {config.features.enableSubscriptions && api.status === 'published' && (
              <button
                onClick={() => setIsSubscribeModalOpen(true)}
                className="inline-flex items-center justify-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors"
              >
                <CreditCard className="h-4 w-4" />
                Subscribe
              </button>
            )}
            {config.features.enableAPITesting && (
              <Link
                to={`/apis/${api.id}/test`}
                className="inline-flex items-center justify-center gap-2 px-4 py-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-200 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-700 transition-colors"
              >
                <PlayCircle className="h-4 w-4" />
                Try this API
              </Link>
            )}
            {safeHref(api.documentation) && (
              <a
                href={safeHref(api.documentation)}
                target="_blank"
                rel="noopener noreferrer"
                className="inline-flex items-center justify-center gap-2 px-4 py-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-200 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-700 transition-colors"
              >
                <ExternalLink className="h-4 w-4" />
                Documentation
              </a>
            )}
          </div>
        </div>

        {/* Metadata */}
        <div className="flex items-center gap-6 mt-6 pt-6 border-t border-neutral-100 dark:border-neutral-700 text-sm text-neutral-500 dark:text-neutral-400">
          <div className="flex items-center gap-1">
            <Clock className="h-4 w-4" />
            Updated {api.updatedAt ? formatDate(api.updatedAt) : '—'}
          </div>
          {api.tenantName && (
            <div>
              Provider:{' '}
              <span className="text-neutral-700 dark:text-neutral-200">{api.tenantName}</span>
            </div>
          )}
          {api.endpoints && (
            <div>
              <span className="text-neutral-700 dark:text-neutral-200">{api.endpoints.length}</span>{' '}
              endpoint{api.endpoints.length !== 1 ? 's' : ''}
            </div>
          )}
          {api.deployments && Object.keys(api.deployments).length > 0 && (
            <div className="flex items-center gap-2">
              <span className="text-neutral-500 dark:text-neutral-400">Available in:</span>
              {(['dev', 'staging', 'production'] as const).map((env) => {
                const deployed = api.deployments?.[env];
                return (
                  <span
                    key={env}
                    className={`inline-flex items-center gap-1 px-2 py-0.5 text-xs font-medium rounded ${
                      deployed
                        ? 'bg-green-50 dark:bg-green-900/20 text-green-700 dark:text-green-400'
                        : 'bg-neutral-100 dark:bg-neutral-700 text-muted'
                    }`}
                  >
                    {deployed ? (
                      <CheckCircle2 className="h-3 w-3" />
                    ) : (
                      <Circle className="h-3 w-3" />
                    )}
                    {env === 'production' ? 'Prod' : env.charAt(0).toUpperCase() + env.slice(1)}
                  </span>
                );
              })}
            </div>
          )}
        </div>
      </div>

      {/* Tabs */}
      <div className="border-b border-neutral-200 dark:border-neutral-700">
        <nav className="flex gap-8" aria-label="API sections">
          {tabs.map((tab) => {
            const Icon = tab.icon;
            return (
              <button
                key={tab.id}
                type="button"
                aria-current={activeTab === tab.id ? 'true' : undefined}
                onClick={() => setActiveTab(tab.id)}
                className={`flex items-center gap-2 py-3 border-b-2 text-sm font-medium transition-colors ${
                  activeTab === tab.id
                    ? 'border-primary-500 text-primary-600 dark:text-primary-400'
                    : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:border-neutral-300 dark:hover:border-neutral-600'
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      {/* Tab Content */}
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700">
        {/* Overview Tab */}
        {activeTab === 'overview' && (
          <div className="p-6">
            <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
              About this API
            </h2>
            <div className="prose prose-gray max-w-none">
              <p>{api.description || 'No detailed description available for this API.'}</p>
            </div>

            {/* Quick Start */}
            <div className="mt-8">
              <h3 className="text-md font-semibold text-neutral-900 dark:text-white mb-3">
                Quick Start
              </h3>
              <div className="bg-neutral-50 dark:bg-neutral-700 rounded-lg p-4">
                <p className="text-sm text-neutral-600 dark:text-neutral-300 mb-3">
                  To use this API, you'll need to:
                </p>
                <ol className="list-decimal list-inside space-y-2 text-sm text-neutral-700 dark:text-neutral-200">
                  <li>Create an application to get client credentials</li>
                  <li>Subscribe your application to this API</li>
                  <li>Use your credentials to authenticate requests</li>
                </ol>
                <div className="mt-4">
                  <Link
                    to="/apps"
                    className="text-sm text-primary-600 hover:text-primary-700 font-medium"
                  >
                    Go to My Applications &rarr;
                  </Link>
                </div>
              </div>
            </div>

            {/* API-specific enrichment (e.g. Chat Completions) */}
            <ChatCompletionsEnrichment
              apiName={api.name}
              onSelectPlan={(planSlug) => {
                setPreselectedPlan(planSlug);
                setIsSubscribeModalOpen(true);
              }}
            />
          </div>
        )}

        {/* Endpoints Tab */}
        {activeTab === 'endpoints' && (
          <div className="divide-y divide-neutral-200 dark:divide-neutral-700">
            {api.endpoints && api.endpoints.length > 0 ? (
              api.endpoints.map((endpoint: APIEndpoint, index: number) => {
                const endpointId = `${endpoint.method}-${endpoint.path}-${index}`;
                const isExpanded = expandedEndpoints.has(endpointId);

                return (
                  <div key={endpointId} className="p-4">
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      onClick={() => toggleEndpoint(endpointId)}
                      className="w-full flex items-center justify-between text-left"
                    >
                      <div className="flex items-center gap-3">
                        <span
                          className={`px-2 py-1 text-xs font-mono font-semibold rounded ${methodColors[endpoint.method] || 'bg-neutral-100 text-neutral-800'}`}
                        >
                          {endpoint.method}
                        </span>
                        <span className="font-mono text-sm text-neutral-700 dark:text-neutral-200">
                          {endpoint.path}
                        </span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-sm text-neutral-500 dark:text-neutral-400">
                          {endpoint.summary}
                        </span>
                        {isExpanded ? (
                          <ChevronDown className="h-4 w-4 text-muted" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-muted" />
                        )}
                      </div>
                    </button>

                    {isExpanded && (
                      <div className="mt-4 pl-16 space-y-4">
                        {endpoint.summary && (
                          <p className="text-sm text-neutral-600 dark:text-neutral-300">
                            {endpoint.summary}
                          </p>
                        )}

                        {endpoint.parameters && endpoint.parameters.length > 0 && (
                          <div>
                            <h4 className="text-sm font-medium text-neutral-900 dark:text-white mb-2">
                              Parameters
                            </h4>
                            <div className="bg-neutral-50 dark:bg-neutral-700 rounded-lg overflow-x-auto">
                              <table className="min-w-full text-sm">
                                <thead>
                                  <tr className="border-b border-neutral-200 dark:border-neutral-600">
                                    <th className="px-3 py-2 text-left font-medium text-neutral-500 dark:text-neutral-400">
                                      Name
                                    </th>
                                    <th className="px-3 py-2 text-left font-medium text-neutral-500 dark:text-neutral-400">
                                      Type
                                    </th>
                                    <th className="px-3 py-2 text-left font-medium text-neutral-500 dark:text-neutral-400">
                                      Required
                                    </th>
                                    <th className="px-3 py-2 text-left font-medium text-neutral-500 dark:text-neutral-400">
                                      Description
                                    </th>
                                  </tr>
                                </thead>
                                <tbody className="divide-y divide-neutral-200 dark:divide-neutral-600">
                                  {endpoint.parameters.map((param, pIndex) => (
                                    <tr key={pIndex}>
                                      <td className="px-3 py-2 font-mono text-neutral-700 dark:text-neutral-200">
                                        {param.name}
                                      </td>
                                      <td className="px-3 py-2 text-neutral-500 dark:text-neutral-400">
                                        {param.in}
                                      </td>
                                      <td className="px-3 py-2">
                                        {param.required ? (
                                          <span className="text-red-600 dark:text-red-400">
                                            Yes
                                          </span>
                                        ) : (
                                          <span className="text-muted">No</span>
                                        )}
                                      </td>
                                      <td className="px-3 py-2 text-neutral-600 dark:text-neutral-300">
                                        {param.description || '-'}
                                      </td>
                                    </tr>
                                  ))}
                                </tbody>
                              </table>
                            </div>
                          </div>
                        )}

                        {endpoint.responses && Object.keys(endpoint.responses).length > 0 && (
                          <div>
                            <h4 className="text-sm font-medium text-neutral-900 dark:text-white mb-2">
                              Responses
                            </h4>
                            <div className="space-y-2">
                              {Object.entries(endpoint.responses).map(([code, response]) => (
                                <div key={code} className="flex items-start gap-2 text-sm">
                                  <span
                                    className={`px-2 py-0.5 rounded font-mono text-xs ${
                                      code.startsWith('2')
                                        ? 'bg-green-100 dark:bg-green-900/30 text-green-800 dark:text-green-400'
                                        : code.startsWith('4')
                                          ? 'bg-amber-100 dark:bg-amber-900/30 text-amber-800 dark:text-amber-400'
                                          : code.startsWith('5')
                                            ? 'bg-red-100 dark:bg-red-900/30 text-red-800 dark:text-red-400'
                                            : 'bg-neutral-100 dark:bg-neutral-700 text-neutral-800 dark:text-neutral-200'
                                    }`}
                                  >
                                    {code}
                                  </span>
                                  <span className="text-neutral-600 dark:text-neutral-300">
                                    {response.description || 'No description'}
                                  </span>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })
            ) : (
              <div className="p-12 text-center">
                <Code2 className="h-8 w-8 text-neutral-300 dark:text-neutral-600 mx-auto mb-3" />
                <p className="text-neutral-500 dark:text-neutral-400">
                  No endpoint information available
                </p>
                <p className="text-sm text-muted mt-1">
                  Check the OpenAPI spec tab for full API documentation
                </p>
              </div>
            )}
          </div>
        )}

        {/* MCP Tools Tab: one trial per API, so a confirmation never carries over */}
        {activeTab === 'tools' && canTryTools && <ApiToolTrial key={api.id} api={api} />}

        {/* OpenAPI Spec Tab */}
        {activeTab === 'openapi' && (
          <div className="p-6">
            {specLoading ? (
              <div className="flex items-center justify-center py-12">
                <Loader2 className="h-6 w-6 text-primary-600 animate-spin" />
              </div>
            ) : openApiSpec ? (
              <div>
                <div className="flex flex-wrap items-center gap-2 mb-4">
                  <h3 className="text-lg font-semibold text-neutral-900 dark:text-white">
                    OpenAPI Specification
                  </h3>
                  <button
                    type="button"
                    className="ml-auto rounded-md border border-neutral-300 px-3 py-1.5 text-sm font-medium dark:border-neutral-600 dark:text-white"
                    onClick={() => setShowRaw(!showRaw)}
                  >
                    {showRaw ? 'Examples' : 'Raw OpenAPI'}
                  </button>
                  <button
                    onClick={copyOpenAPISpec}
                    className="inline-flex items-center gap-2 px-3 py-1.5 text-sm text-neutral-600 dark:text-neutral-300 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
                  >
                    {copiedSpec ? (
                      <>
                        <Check className="h-4 w-4 text-green-500" />
                        Copied!
                      </>
                    ) : (
                      <>
                        <Copy className="h-4 w-4" />
                        Copy
                      </>
                    )}
                  </button>
                </div>
                {showRaw && copySpecFailed && (
                  <p role="alert" className="mb-4 text-sm text-red-600 dark:text-red-400">
                    Could not copy the OpenAPI specification. Try again or copy the text below
                    manually.
                  </p>
                )}
                {showRaw ? (
                  <pre className="bg-neutral-900 text-neutral-100 p-4 rounded-lg overflow-auto max-h-[600px] text-sm">
                    <code>{JSON.stringify(openApiSpec, null, 2)}</code>
                  </pre>
                ) : (
                  <OpenAPISummary
                    spec={openApiSpec}
                    methodColors={methodColors}
                    onTryIt={
                      config.features.enableAPITesting
                        ? (request) => navigate(`/apis/${api.id}/test`, { state: { request } })
                        : undefined
                    }
                  />
                )}
              </div>
            ) : (
              <div className="text-center py-12">
                <FileJson className="h-8 w-8 text-neutral-300 dark:text-neutral-600 mx-auto mb-3" />
                <p className="text-neutral-500 dark:text-neutral-400">
                  No OpenAPI specification available
                </p>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Subscribe Modal */}
      {api.name === CHAT_COMPLETIONS_API_NAME ? (
        <SubscribeModal
          isOpen={isSubscribeModalOpen}
          onClose={() => {
            setIsSubscribeModalOpen(false);
            setSubscribeError(null);
            setPreselectedPlan(undefined);
          }}
          onSubmit={handleSubscribe}
          api={api}
          isLoading={subscribeMutation.isPending}
          error={subscribeError}
          customPlans={chatCompletionsCustomPlans}
          defaultPlan={preselectedPlan}
        />
      ) : (
        <SubscribeWithPlanModal
          isOpen={isSubscribeModalOpen}
          onClose={() => {
            setIsSubscribeModalOpen(false);
            setSubscribeError(null);
            setPreselectedPlan(undefined);
          }}
          onSubmit={handleSubscribeWithPlan}
          api={api}
          isLoading={subscribeMutation.isPending}
          error={subscribeError}
        />
      )}

      {/* Subscription Success Modal */}
      {subscriptionResult && (
        <Modal
          onClose={() => setSubscriptionResult(null)}
          className="fixed inset-0 z-50 overflow-y-auto"
        >
          <div
            aria-hidden="true"
            className="fixed inset-0 bg-black/50 transition-opacity"
            onClick={() => setSubscriptionResult(null)}
          />
          <div className="flex min-h-full items-center justify-center p-4">
            <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-md w-full p-6">
              <div className="text-center mb-6">
                <div
                  className={`mx-auto w-12 h-12 rounded-full flex items-center justify-center mb-4 ${
                    subscriptionResult.provisioningStatus === 'failed'
                      ? 'bg-red-100 dark:bg-red-900/30'
                      : 'bg-green-100 dark:bg-green-900/30'
                  }`}
                >
                  {subscriptionResult.provisioningStatus === 'failed' ? (
                    <AlertCircle className="h-6 w-6 text-red-600 dark:text-red-400" />
                  ) : (
                    <Check className="h-6 w-6 text-green-600 dark:text-green-400" />
                  )}
                </div>
                <ModalTitle
                  as="h2"
                  className="text-xl font-semibold text-neutral-900 dark:text-white"
                >
                  {subscriptionResult.provisioningStatus === 'failed'
                    ? 'Subscription Created (Provisioning Issue)'
                    : 'Subscription Created!'}
                </ModalTitle>
                <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
                  {subscriptionResult.subscription.status === 'pending'
                    ? 'Your subscription is pending approval from the API provider.'
                    : subscriptionResult.provisioningStatus === 'failed'
                      ? 'Your subscription is active but gateway provisioning encountered an issue.'
                      : 'Your subscription is now active. Use your application credentials to authenticate.'}
                </p>
              </div>

              {subscriptionResult.subscription.status === 'pending' && (
                <div className="bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg p-3 mb-4">
                  <div className="flex items-start gap-2">
                    <Clock className="h-5 w-5 text-amber-600 dark:text-amber-400 flex-shrink-0 mt-0.5" />
                    <p className="text-sm text-amber-800 dark:text-amber-300">
                      The API provider will review your request. You&apos;ll be notified once it is
                      approved.
                    </p>
                  </div>
                </div>
              )}

              {subscriptionResult.provisioningStatus === 'failed' && (
                <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-3 mb-4">
                  <div className="flex items-start gap-2">
                    <AlertCircle className="h-5 w-5 text-red-500 flex-shrink-0 mt-0.5" />
                    <p className="text-sm text-red-700 dark:text-red-400">
                      {subscriptionResult.provisioningError ||
                        'Gateway provisioning failed. Please contact your administrator.'}
                    </p>
                  </div>
                </div>
              )}

              {subscriptionResult.oauthClientId && (
                <div className="bg-neutral-50 dark:bg-neutral-700 rounded-lg p-4 mb-4">
                  <p className="text-xs font-medium text-neutral-500 dark:text-neutral-400 mb-1">
                    OAuth2 Client ID
                  </p>
                  <code className="text-sm text-neutral-900 dark:text-white break-all">
                    {subscriptionResult.oauthClientId}
                  </code>
                </div>
              )}

              <div className="bg-neutral-50 dark:bg-neutral-700 rounded-lg p-4 mb-6">
                <p className="text-sm text-neutral-600 dark:text-neutral-300">
                  {subscriptionResult.oauthClientId ? (
                    <>
                      This API uses OAuth2 authentication. Use your application&apos;s{' '}
                      <strong>client_id</strong> and <strong>client_secret</strong> to obtain a
                      Bearer token via the client_credentials flow.
                    </>
                  ) : (
                    <>API Key · Use your application key in the X-API-Key header.</>
                  )}
                </p>
                <div className="mt-3">
                  <Link
                    to="/apps"
                    className="text-sm text-primary-600 hover:text-primary-700 font-medium"
                  >
                    View My Applications &rarr;
                  </Link>
                </div>
              </div>

              <button
                type="button"
                onClick={() => setSubscriptionResult(null)}
                className="w-full px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors"
              >
                Done
              </button>
            </div>
          </div>
        </Modal>
      )}
    </div>
  );
}

export default APIDetail;
