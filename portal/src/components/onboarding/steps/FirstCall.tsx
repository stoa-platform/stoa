/**
 * Step 4: First Call — credentials + curl example
 */

import { Copy, Check, ExternalLink } from 'lucide-react';
import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { config } from '../../../config';
import { shellQuote } from '../../../utils/shell';
import { SecretText } from '../../common/SecretText';
import type { Application, API } from '../../../types';
import type { UseCase } from './ChooseUseCase';

interface FirstCallProps {
  app: Application | null;
  selectedApi: API | null;
  useCase: UseCase;
  onFinish: () => void;
}

function demoGateway() {
  const configured = config.testing?.gatewayBaseUrl;
  try {
    const url = new URL(configured || config.mcp.baseUrl);
    const loopback = ['localhost', '127.0.0.1', '[::1]'].includes(url.hostname);
    if (
      (!configured && url.port !== '8081') ||
      url.username ||
      url.password ||
      url.search ||
      url.hash ||
      url.pathname !== '/' ||
      url.origin === new URL(config.api.baseUrl, window.location.origin).origin ||
      url.hostname === 'mock-backend' ||
      ['8000', '9090', '8080'].includes(url.port)
    )
      return null;
    if (loopback && url.port && ['http:', 'https:'].includes(url.protocol)) return url.origin;
    if (
      configured &&
      url.protocol === 'https:' &&
      url.origin === new URL(config.mcp.baseUrl).origin
    )
      return url.origin;
  } catch {
    return null;
  }
  return null;
}

export function FirstCall({ app, selectedApi, useCase, onFinish }: FirstCallProps) {
  const { t } = useTranslation('onboarding');
  const [copied, setCopied] = useState<string | null>(null);
  const [copyError, setCopyError] = useState(false);

  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(null), 2000);
    return () => clearTimeout(timer);
  }, [copied]);

  const apiBaseUrl = config.api.baseUrl;
  const mcpBaseUrl = config.mcp.baseUrl;

  const demo =
    selectedApi?.id === 'demo-api-client' &&
    selectedApi.tenantId === 'demo-client' &&
    useCase === 'rest-api';
  const gateway = demo ? demoGateway() : null;
  const invalid = demo && (!gateway || !app?.api_key);
  const curlCommand = demo
    ? `curl -i -X GET "${gateway}/apis/demo-api-client/get" -H "X-API-Key: $STOA_API_KEY"`
    : selectedApi
      ? `curl -X GET ${shellQuote(`${apiBaseUrl}/v1/portal/apis/${encodeURIComponent(selectedApi.id)}`)} \\
  -H "Authorization: Bearer $TOKEN" \\
  -H "Content-Type: application/json"`
      : `curl -X GET ${shellQuote(`${apiBaseUrl}/v1/portal/apis`)} \\
  -H "Authorization: Bearer $TOKEN"`;

  const mcpConfig = app
    ? `{
  "mcpServers": {
    "stoa": {
      "url": "${mcpBaseUrl}/mcp/sse",
      "transport": "sse"
    }
  }
}`
    : '';

  const handleCopy = async (text: string, id: string) => {
    try {
      if (!navigator.clipboard?.writeText) throw new Error('Clipboard unavailable');
      await navigator.clipboard.writeText(text);
    } catch {
      setCopied(null);
      setCopyError(true);
      return;
    }

    setCopyError(false);
    setCopied(id);
  };

  return (
    <div className="max-w-2xl mx-auto space-y-6">
      <div className="text-center">
        <h2 className="text-2xl font-bold text-neutral-900 dark:text-white">
          {t(invalid ? 'firstCall.gatewayError' : 'firstCall.title')}
        </h2>
        <p className="mt-2 text-neutral-500 dark:text-neutral-400">
          {!invalid && t(demo ? 'firstCall.keyHelp' : 'firstCall.subtitle')}
        </p>
      </div>

      {/* Credentials summary */}
      {app && (
        <div className="bg-neutral-50 dark:bg-neutral-900 rounded-lg border border-neutral-200 dark:border-neutral-700 p-4">
          <h3 className="text-sm font-semibold text-neutral-900 dark:text-white mb-3">
            {t('firstCall.credentials')}
          </h3>
          <dl className="space-y-2 text-sm">
            <div className="flex justify-between">
              <dt className="text-neutral-500 dark:text-neutral-400">{t('firstCall.appName')}</dt>
              <dd className="font-mono text-neutral-900 dark:text-white">{app.name}</dd>
            </div>
            {app.api_key && (
              <div className="break-all">
                <dt>{t('firstCall.keyReminder')}</dt>
                <dd>
                  <code>{app.api_key}</code>
                </dd>
              </div>
            )}
            {app.client_id && (
              <div className="flex justify-between">
                <dt className="text-neutral-500 dark:text-neutral-400">
                  {t('firstCall.clientId')}
                </dt>
                <dd className="font-mono text-neutral-900 dark:text-white">{app.client_id}</dd>
              </div>
            )}
            {app.client_secret && (
              <div className="flex justify-between items-center">
                <dt className="text-neutral-500 dark:text-neutral-400">
                  {t('firstCall.clientSecret')}
                </dt>
                <dd className="flex items-center gap-2">
                  <code className="font-mono text-xs bg-yellow-50 dark:bg-yellow-900/20 text-yellow-800 dark:text-yellow-300 px-2 py-0.5 rounded">
                    <SecretText value={app.client_secret} label={t('firstCall.clientSecret')} />
                  </code>
                  <button
                    onClick={() => handleCopy(app.client_secret!, 'secret')}
                    className="text-muted hover:text-neutral-600 dark:hover:text-neutral-300"
                    title={t('firstCall.copySecret')}
                  >
                    {copied === 'secret' ? (
                      <Check className="h-4 w-4 text-green-500" />
                    ) : (
                      <Copy className="h-4 w-4" />
                    )}
                  </button>
                </dd>
              </div>
            )}
          </dl>
          {app.client_secret && (
            <p className="mt-3 text-xs text-yellow-600 dark:text-yellow-400">
              {t('firstCall.secretWarning')}
            </p>
          )}
        </div>
      )}

      {copyError && (
        <p
          role="alert"
          data-testid="first-call-copy-error"
          className="text-sm text-red-600 dark:text-red-400"
        >
          {t('common:common.error')}
        </p>
      )}

      {/* curl example */}
      {!invalid && (
        <div>
          <div className="flex items-center justify-between mb-2">
            <h3 className="text-sm font-semibold text-neutral-900 dark:text-white">
              {useCase === 'mcp-agent' ? t('firstCall.mcpConfig') : t('firstCall.exampleCall')}
            </h3>
            <button
              onClick={() =>
                handleCopy(useCase === 'mcp-agent' ? mcpConfig : curlCommand, 'example')
              }
              className="text-xs text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300 flex items-center gap-1"
            >
              {copied === 'example' ? (
                <>
                  <Check className="h-3 w-3 text-green-500" /> {t('firstCall.copied')}
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" /> {t('firstCall.copy')}
                </>
              )}
            </button>
          </div>
          <pre className="bg-neutral-900 dark:bg-neutral-950 text-neutral-100 rounded-lg p-4 text-sm overflow-x-auto">
            <code>{useCase === 'mcp-agent' ? mcpConfig : curlCommand}</code>
          </pre>
        </div>
      )}

      {/* Links */}
      <div className="flex flex-wrap gap-3">
        {selectedApi && !invalid && (
          <a
            href={`/apis/${selectedApi.id}/test`}
            className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-primary-600 dark:text-primary-400 bg-primary-50 dark:bg-primary-900/20 rounded-lg hover:bg-primary-100 dark:hover:bg-primary-900/30 transition-colors"
          >
            {t('firstCall.trySandbox')}
            <ExternalLink className="h-3.5 w-3.5" />
          </a>
        )}
        <a
          href={config.services.docs.url}
          target="_blank"
          rel="noopener noreferrer"
          className="inline-flex items-center gap-1.5 px-4 py-2 text-sm font-medium text-neutral-600 dark:text-neutral-400 bg-neutral-50 dark:bg-neutral-900 rounded-lg hover:bg-neutral-100 dark:hover:bg-neutral-800 transition-colors"
        >
          {t('firstCall.documentation')}
          <ExternalLink className="h-3.5 w-3.5" />
        </a>
      </div>

      {/* Finish */}
      <div className="flex justify-center pt-4">
        <button
          onClick={onFinish}
          className="px-8 py-3 bg-primary-600 text-white rounded-lg font-medium hover:bg-primary-700 transition-colors"
        >
          {t('firstCall.goToDashboard')}
        </button>
      </div>
    </div>
  );
}
