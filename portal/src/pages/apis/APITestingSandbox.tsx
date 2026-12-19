/**
 * API Testing Sandbox Page
 *
 * Interactive sandbox for testing API endpoints with environment selection,
 * request building, and response viewing.
 */

import { useState, useEffect } from 'react';
import { useLocation, useParams, useNavigate, Link } from 'react-router-dom';
import {
  ArrowLeft,
  FlaskConical,
  BookOpen,
  AlertCircle,
  Loader2,
  History,
  Trash2,
} from 'lucide-react';
import { useAPI } from '../../hooks/useAPIs';
import { config } from '../../config';
import { usePortalEnvironment } from '../../contexts/EnvironmentContext';
import {
  EnvironmentSelector,
  RequestBuilder,
  ResponseViewer,
  SandboxConfirmationModal,
} from '../../components/testing';
import type { Environment } from '../../components/testing';
import { isValidPath, supportsBody, validatePrefill } from '../../components/testing/http';
import type { RequestConfig } from '../../components/testing';
import type { ResponseData } from '../../components/testing';

// Define available environments based on portal mode
const getAvailableEnvironments = (
  source?: Pick<ReturnType<typeof usePortalEnvironment>, 'environments' | 'loading' | 'error'>
): Environment[] => {
  if (config.testing.gatewayBaseUrl) {
    return !source || source.loading || source.error
      ? []
      : source.environments
          .filter((environment) => environment.is_current)
          .map((environment) => ({
            id: environment.name,
            name: environment.name,
            displayName: environment.label,
            baseUrl: config.testing.gatewayBaseUrl,
            isProduction: environment.name === 'prod',
          }));
  }
  const isProductionPortal = config.portalMode === 'production';

  if (isProductionPortal) {
    return [
      {
        id: 'prod',
        name: 'prod',
        displayName: 'Production',
        baseUrl: `https://apis.${config.baseDomain}`,
        isProduction: true,
      },
    ];
  }

  // Non-production portal has multiple environments
  const envList = config.testing?.availableEnvironments || ['dev'];
  return envList.map((env: string) => ({
    id: env,
    name: env,
    displayName: env === 'dev' ? 'Development' : env.charAt(0).toUpperCase() + env.slice(1),
    baseUrl: `https://apis.${env === 'prod' ? '' : env + '.'}${config.baseDomain}`,
    isProduction: env === 'prod',
  }));
};

interface TestHistoryItem {
  id: string;
  timestamp: Date;
  method: string;
  path: string;
  status: number;
  timing: number;
}

export function APITestingSandbox() {
  const { id } = useParams<{ id: string }>();
  const navigate = useNavigate();
  const request = validatePrefill(useLocation().state?.request);

  const { data: api, isLoading: apiLoading, isError, error } = useAPI(id);

  const environmentSource = usePortalEnvironment();
  const environments = getAvailableEnvironments(environmentSource);
  const [storedEnvironment, setSelectedEnvironment] = useState<Environment | null>(
    environments[0] || null
  );
  const selectedEnvironment = config.testing.gatewayBaseUrl
    ? (environments[0] ?? null)
    : storedEnvironment;
  const requestBaseUrl = selectedEnvironment
    ? `${selectedEnvironment.baseUrl}${
        config.testing.gatewayBaseUrl && api ? `/apis/${encodeURIComponent(api.id)}` : ''
      }`
    : '';

  const [response, setResponse] = useState<ResponseData | null>(null);
  const [isRequestLoading, setIsRequestLoading] = useState(false);

  // Sandbox confirmation for production
  const [showConfirmation, setShowConfirmation] = useState(false);
  const [sessionConfirmed, setSessionConfirmed] = useState(false);
  const [pendingRequest, setPendingRequest] = useState<RequestConfig | null>(null);

  // Test history
  const [testHistory, setTestHistory] = useState<TestHistoryItem[]>([]);

  const isProductionPortal = config.portalMode === 'production';
  const requireConfirmation = isProductionPortal && config.testing?.requireSandboxConfirmation;

  // Reset confirmation when environment changes
  useEffect(() => {
    if (selectedEnvironment?.isProduction) {
      // Keep session confirmed if already confirmed
    } else {
      setSessionConfirmed(false);
    }
  }, [selectedEnvironment]);

  const executeRequest = async (requestConfig: RequestConfig) => {
    if (!selectedEnvironment || !isValidPath(requestConfig.path)) return;

    // Check if we need confirmation for production
    if (requireConfirmation && selectedEnvironment.isProduction && !sessionConfirmed) {
      setPendingRequest(requestConfig);
      setShowConfirmation(true);
      return;
    }

    setIsRequestLoading(true);
    setResponse(null);

    const startTime = performance.now();

    try {
      // Build the full URL with query params
      let url = `${requestBaseUrl}${requestConfig.path}`;
      const enabledParams = requestConfig.queryParams.filter((p) => p.enabled && p.key);
      if (enabledParams.length > 0) {
        const params = new URLSearchParams();
        enabledParams.forEach((p) => params.append(p.key, p.value));
        url += `?${params.toString()}`;
      }

      // Build headers
      const headers: Record<string, string> = {};
      requestConfig.headers
        .filter((h) => h.enabled && h.key)
        .forEach((h) => {
          headers[h.key] = h.value;
        });

      // Make the request
      const fetchResponse = await fetch(url, {
        method: requestConfig.method,
        headers,
        body:
          supportsBody(requestConfig.method) && requestConfig.body ? requestConfig.body : undefined,
        credentials: 'include', // Include cookies for auth
      });

      const endTime = performance.now();
      const totalTime = endTime - startTime;

      // Parse response headers
      const responseHeaders: Record<string, string> = {};
      fetchResponse.headers.forEach((value, key) => {
        responseHeaders[key] = value;
      });

      // Parse response body
      const rawBody = await fetchResponse.text();
      let body: unknown = rawBody;
      const contentType = fetchResponse.headers.get('content-type');
      if (contentType?.includes('application/json')) {
        try {
          body = rawBody.trim() ? JSON.parse(rawBody) : null;
        } catch {
          body = rawBody;
        }
      }

      const responseData: ResponseData = {
        status: fetchResponse.status,
        statusText: fetchResponse.statusText,
        headers: responseHeaders,
        body,
        rawBody,
        timing: {
          total: totalTime,
        },
      };

      setResponse(responseData);

      // Add to history
      setTestHistory((prev) => [
        {
          id: Date.now().toString(),
          timestamp: new Date(),
          method: requestConfig.method,
          path: requestConfig.path,
          status: fetchResponse.status,
          timing: totalTime,
        },
        ...prev.slice(0, 9), // Keep last 10
      ]);
    } catch (err) {
      const endTime = performance.now();
      const totalTime = endTime - startTime;

      setResponse({
        status: 0,
        statusText: 'Network Error',
        headers: {},
        body: null,
        timing: { total: totalTime },
        error: (err as Error).message || 'Failed to make request',
      });
    } finally {
      setIsRequestLoading(false);
    }
  };

  const handleConfirmSandbox = () => {
    setSessionConfirmed(true);
    setShowConfirmation(false);

    // Execute pending request
    if (pendingRequest) {
      executeRequest(pendingRequest);
      setPendingRequest(null);
    }
  };

  const clearHistory = () => {
    setTestHistory([]);
  };

  // Loading state
  if (apiLoading) {
    return (
      <div className="flex items-center justify-center py-12">
        <div className="text-center">
          <Loader2 className="h-8 w-8 animate-spin text-primary-600 mx-auto mb-4" />
          <p className="text-neutral-500 dark:text-neutral-400">Loading API details...</p>
        </div>
      </div>
    );
  }

  // Error state
  if (isError || !api) {
    return (
      <div className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg p-6">
        <div className="flex items-start gap-3">
          <AlertCircle className="h-5 w-5 text-red-500 mt-0.5" />
          <div>
            <h3 className="font-medium text-red-800 dark:text-red-300">Failed to load API</h3>
            <p className="text-sm text-red-600 dark:text-red-400 mt-1">
              {(error as Error)?.message || 'API not found or an unexpected error occurred'}
            </p>
            <button
              onClick={() => navigate('/apis')}
              className="mt-4 px-4 py-2 text-red-700 dark:text-red-400 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg text-sm font-medium transition-colors"
            >
              Back to API Catalog
            </button>
          </div>
        </div>
      </div>
    );
  }

  // Get default path from API endpoints
  const defaultPath = api.endpoints?.[0]?.path || '/';

  return (
    <div className="space-y-6">
      {/* Back Button */}
      <Link
        to={`/apis/${id}`}
        className="inline-flex items-center gap-2 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white transition-colors"
      >
        <ArrowLeft className="h-4 w-4" />
        Back to API Details
      </Link>

      {/* Header */}
      <div className="flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4">
        <div className="flex items-center gap-4">
          <div className="p-3 bg-primary-50 dark:bg-primary-900/30 rounded-xl">
            <FlaskConical className="h-8 w-8 text-primary-600" />
          </div>
          <div>
            <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">
              API Testing Sandbox
            </h1>
            <p className="text-neutral-500 dark:text-neutral-400 mt-1">
              Test{' '}
              <span className="font-medium text-neutral-700 dark:text-neutral-300">{api.name}</span>{' '}
              endpoints
            </p>
          </div>
        </div>

        <Link
          to={`/apis/${id}`}
          className="inline-flex items-center gap-2 px-4 py-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-800 transition-colors text-sm font-medium"
        >
          <BookOpen className="h-4 w-4" />
          View API Documentation
        </Link>
      </div>

      {/* Production Warning Banner */}
      {isProductionPortal && selectedEnvironment?.isProduction && (
        <div className="bg-amber-50 dark:bg-amber-900/30 border border-amber-200 dark:border-amber-800 rounded-lg p-4">
          <div className="flex items-start gap-3">
            <AlertCircle className="h-5 w-5 text-amber-600 mt-0.5 flex-shrink-0" />
            <div>
              <h3 className="font-medium text-amber-800 dark:text-amber-300">
                Production Environment
              </h3>
              <p className="text-sm text-amber-700 dark:text-amber-400 mt-1">
                You are testing against the production API. Requests are logged and may affect
                production data.
                {sessionConfirmed && ' Session confirmed for this testing session.'}
              </p>
            </div>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        {/* Left Panel - Request */}
        <div className="lg:col-span-2 space-y-6">
          {/* Environment Selector */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-4">
            <EnvironmentSelector
              environments={environments}
              selectedEnvironment={selectedEnvironment}
              onSelect={setSelectedEnvironment}
            />
          </div>

          {/* Request Builder */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-4">
            <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">Request</h2>
            <RequestBuilder
              baseUrl={requestBaseUrl}
              initialPath={defaultPath}
              initialRequest={request}
              onSubmit={executeRequest}
              isLoading={isRequestLoading}
              disabled={!selectedEnvironment}
            />
          </div>

          {/* Response Viewer */}
          <div>
            <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
              Response
            </h2>
            <ResponseViewer response={response} isLoading={isRequestLoading} />
          </div>
        </div>

        {/* Right Panel - History & Info */}
        <div className="space-y-6">
          {/* Test History */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-4">
            <div className="flex items-center justify-between mb-4">
              <h3 className="font-semibold text-neutral-900 dark:text-white flex items-center gap-2">
                <History className="h-4 w-4" />
                Recent Tests
              </h3>
              {testHistory.length > 0 && (
                <button
                  onClick={clearHistory}
                  className="text-xs text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 flex items-center gap-1"
                >
                  <Trash2 className="h-3 w-3" />
                  Clear
                </button>
              )}
            </div>

            {testHistory.length === 0 ? (
              <p className="text-sm text-neutral-500 dark:text-neutral-400 text-center py-4">
                No recent tests
              </p>
            ) : (
              <div className="space-y-2">
                {testHistory.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between py-2 px-2 rounded hover:bg-neutral-50 dark:hover:bg-neutral-800 text-sm"
                  >
                    <div className="flex items-center gap-2 min-w-0">
                      <span
                        className={`
                        px-1.5 py-0.5 text-xs font-medium rounded
                        ${item.method === 'GET' ? 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400' : ''}
                        ${item.method === 'POST' ? 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400' : ''}
                        ${item.method === 'PUT' ? 'bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400' : ''}
                        ${item.method === 'DELETE' ? 'bg-red-100 dark:bg-red-900/20 text-red-700 dark:text-red-400' : ''}
                        ${item.method === 'PATCH' ? 'bg-purple-100 dark:bg-purple-900/30 text-purple-700 dark:text-purple-400' : ''}
                      `}
                      >
                        {item.method}
                      </span>
                      <span
                        className="text-neutral-600 dark:text-neutral-400 truncate"
                        title={item.path}
                      >
                        {item.path}
                      </span>
                    </div>
                    <div className="flex items-center gap-2 flex-shrink-0">
                      <span
                        className={`
                        text-xs font-medium
                        ${item.status >= 200 && item.status < 300 ? 'text-green-600 dark:text-green-400' : ''}
                        ${item.status >= 400 ? 'text-red-600 dark:text-red-400' : ''}
                        ${item.status >= 300 && item.status < 400 ? 'text-blue-600 dark:text-blue-400' : ''}
                      `}
                      >
                        {item.status}
                      </span>
                      <span className="text-xs text-muted">
                        {item.timing < 1000
                          ? `${item.timing.toFixed(0)}ms`
                          : `${(item.timing / 1000).toFixed(1)}s`}
                      </span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* API Info */}
          <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-4">
            <h3 className="font-semibold text-neutral-900 dark:text-white mb-3">API Information</h3>
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-neutral-500 dark:text-neutral-400">Name</dt>
                <dd className="text-neutral-900 dark:text-white font-medium">{api.name}</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-neutral-500 dark:text-neutral-400">Version</dt>
                <dd className="text-neutral-900 dark:text-white">{api.version}</dd>
              </div>
              {api.category && (
                <div className="flex justify-between">
                  <dt className="text-neutral-500 dark:text-neutral-400">Category</dt>
                  <dd className="text-neutral-900 dark:text-white">{api.category}</dd>
                </div>
              )}
              <div className="flex justify-between">
                <dt className="text-neutral-500 dark:text-neutral-400">Endpoints</dt>
                <dd className="text-neutral-900 dark:text-white">{api.endpoints?.length || 0}</dd>
              </div>
            </dl>
          </div>

          {/* Tips */}
          <div className="bg-blue-50 dark:bg-blue-900/30 rounded-lg border border-blue-200 dark:border-blue-800 p-4">
            <h3 className="font-medium text-blue-900 dark:text-blue-300 mb-2">Testing Tips</h3>
            <ul className="text-sm text-blue-700 dark:text-blue-400 space-y-1">
              <li>• Use query params for filtering results</li>
              <li>• Add Authorization header for protected endpoints</li>
              <li>• Check response headers for rate limit info</li>
              <li>• Use "Format JSON" to prettify request body</li>
            </ul>
          </div>
        </div>
      </div>

      {/* Sandbox Confirmation Modal */}
      <SandboxConfirmationModal
        isOpen={showConfirmation}
        onClose={() => {
          setShowConfirmation(false);
          setPendingRequest(null);
        }}
        onConfirm={handleConfirmSandbox}
        environmentName={selectedEnvironment?.displayName || 'Production'}
      />
    </div>
  );
}

export default APITestingSandbox;
