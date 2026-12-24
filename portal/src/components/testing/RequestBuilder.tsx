/**
 * Request Builder Component
 *
 * Form for building API requests with method, path, headers, and body.
 */

import { useState } from 'react';
import { useTranslation } from 'react-i18next';
import { Plus, Trash2, Send, Loader2 } from 'lucide-react';
import { config } from '../../config';
import { buildRequestUrl, isSensitiveName, maskPath, supportsBody, verbs } from './http';
import '../../i18n';

export interface Header {
  key: string;
  value: string;
  enabled: boolean;
}

export interface RequestConfig {
  method: (typeof verbs)[number];
  path: string;
  headers: Header[];
  body: string;
  queryParams: Header[];
}

interface RequestBuilderProps {
  baseUrl: string;
  initialRequest?: RequestConfig;
  initialPath?: string;
  initialMethod?: RequestConfig['method'];
  onSubmit: (request: RequestConfig) => void;
  isLoading?: boolean;
  disabled?: boolean;
}

const METHOD_COLORS: Partial<Record<RequestConfig['method'], string>> = {
  GET: 'bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 border-green-300 dark:border-green-700',
  POST: 'bg-blue-100 dark:bg-blue-900/30 text-blue-700 dark:text-blue-400 border-blue-300 dark:border-blue-700',
  PUT: 'bg-amber-100 dark:bg-amber-900/30 text-amber-700 dark:text-amber-400 border-amber-300 dark:border-amber-700',
  DELETE:
    'bg-red-100 dark:bg-red-900/30 text-red-700 dark:text-red-400 border-red-300 dark:border-red-700',
  PATCH:
    'bg-purple-100 dark:bg-purple-900/30 text-purple-700 dark:text-purple-400 border-purple-300 dark:border-purple-700',
};

export function RequestBuilder({
  baseUrl,
  initialRequest: initial,
  initialPath = '/',
  initialMethod = 'GET',
  onSubmit,
  isLoading = false,
  disabled = false,
}: RequestBuilderProps) {
  const { t } = useTranslation();
  const label = (key: string, en: string, values?: Record<string, string | number>) => {
    const translated = config.features.enableI18n
      ? String(t(key, { defaultValue: en, ...values }))
      : en;
    if (!values) return translated;
    return Object.entries(values).reduce(
      (text, [name, value]) => text.split(`{{${name}}}`).join(String(value)),
      translated
    );
  };
  const [method, setMethod] = useState(initial?.method ?? initialMethod);
  const [path, setPath] = useState(initial?.path ?? initialPath);
  const defaults: Header[] = [
    { key: 'Content-Type', value: 'application/json', enabled: true },
    { key: 'Accept', value: 'application/json', enabled: true },
  ];
  const [headers, setHeaders] = useState(initial?.headers ?? defaults);
  const [queryParams, setQueryParams] = useState<Header[]>(initial?.queryParams ?? []);
  const [body, setBody] = useState(initial?.body ?? '');
  const [shown, setShown] = useState<string[]>([]);
  const toggleShown = (id: string) =>
    setShown((ids) => (ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]));
  const [activeTab, setActiveTab] = useState<'params' | 'headers' | 'body'>('params');

  const addHeader = () => {
    setHeaders([...headers, { key: '', value: '', enabled: true }]);
  };

  const updateHeader = (index: number, field: keyof Header, value: string | boolean) => {
    const newHeaders = [...headers];
    newHeaders[index] = { ...newHeaders[index], [field]: value };
    setHeaders(newHeaders);
  };

  const removeHeader = (index: number) => {
    setShown([]); // indexes shift: hide everything again
    setHeaders(headers.filter((_, i) => i !== index));
  };

  const addQueryParam = () => {
    setQueryParams([...queryParams, { key: '', value: '', enabled: true }]);
  };

  const updateQueryParam = (index: number, field: keyof Header, value: string | boolean) => {
    const newParams = [...queryParams];
    newParams[index] = { ...newParams[index], [field]: value };
    setQueryParams(newParams);
  };

  const removeQueryParam = (index: number) => {
    setShown([]); // indexes shift: hide everything again
    setQueryParams(queryParams.filter((_, i) => i !== index));
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    onSubmit({
      method,
      path,
      headers: headers.filter((h) => h.enabled && h.key),
      queryParams: queryParams.filter((p) => p.enabled && p.key),
      body,
    });
  };

  const showBodyTab = supportsBody(method);

  return (
    <form onSubmit={handleSubmit} className="space-y-4">
      {/* URL Bar */}
      <div className="flex gap-2">
        <select
          aria-label={label('testing.httpMethod', 'HTTP method')}
          value={method}
          onChange={(e) => setMethod(e.target.value as RequestConfig['method'])}
          disabled={disabled}
          className={`
            px-3 py-2.5 border rounded-lg font-medium text-sm
            focus:ring-2 focus:ring-primary-500 focus:border-primary-500
            disabled:opacity-50 disabled:cursor-not-allowed
            ${METHOD_COLORS[method] ?? 'bg-neutral-100 text-neutral-800'}
          `}
        >
          {verbs.map((m) => (
            <option key={m} value={m}>
              {m}
            </option>
          ))}
        </select>

        <div className="flex-1 relative">
          <input
            aria-label={label('testing.requestPath', 'Request path')}
            type="text"
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="/api/v1/resource"
            disabled={disabled}
            className="w-full px-3 py-2.5 border border-neutral-300 dark:border-neutral-600 rounded-lg focus:ring-2 focus:ring-primary-500 focus:border-primary-500 disabled:bg-neutral-100 dark:disabled:bg-neutral-700 disabled:cursor-not-allowed font-mono text-sm dark:bg-neutral-800 dark:text-white"
          />
        </div>

        <button
          type="submit"
          disabled={disabled || isLoading || method === 'TRACE'}
          className="inline-flex items-center gap-2 px-4 py-2.5 bg-primary-600 text-white rounded-lg hover:bg-primary-700 transition-colors disabled:opacity-50 disabled:cursor-not-allowed font-medium"
        >
          {isLoading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Send className="h-4 w-4" />}
          Send
        </button>
      </div>

      {method === 'TRACE' && <p role="status">Browsers cannot send TRACE requests.</p>}

      {/* Full URL Preview */}
      <div className="text-xs text-neutral-500 dark:text-neutral-400">
        <span className="font-medium">Full URL:</span>{' '}
        <code className="bg-neutral-100 dark:bg-neutral-700 text-neutral-800 dark:text-neutral-100 px-2 py-0.5 rounded break-all">
          {buildRequestUrl(
            baseUrl + maskPath(path),
            queryParams.map((p) => (isSensitiveName(p.key) ? { ...p, value: '***' } : p))
          )}
        </code>
      </div>

      {/* Tabs */}
      <div className="border-b border-neutral-200 dark:border-neutral-700">
        <nav className="flex gap-4">
          <button
            type="button"
            onClick={() => setActiveTab('params')}
            className={`
              py-2 px-1 border-b-2 text-sm font-medium transition-colors
              ${
                activeTab === 'params'
                  ? 'border-primary-600 text-primary-600'
                  : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300'
              }
            `}
          >
            Query Params
            {queryParams.filter((p) => p.enabled && p.key).length > 0 && (
              <span className="ml-1.5 px-1.5 py-0.5 text-xs bg-neutral-100 dark:bg-neutral-700 rounded-full">
                {queryParams.filter((p) => p.enabled && p.key).length}
              </span>
            )}
          </button>
          <button
            type="button"
            onClick={() => setActiveTab('headers')}
            className={`
              py-2 px-1 border-b-2 text-sm font-medium transition-colors
              ${
                activeTab === 'headers'
                  ? 'border-primary-600 text-primary-600'
                  : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300'
              }
            `}
          >
            Headers
            {headers.filter((h) => h.enabled && h.key).length > 0 && (
              <span className="ml-1.5 px-1.5 py-0.5 text-xs bg-neutral-100 dark:bg-neutral-700 rounded-full">
                {headers.filter((h) => h.enabled && h.key).length}
              </span>
            )}
          </button>
          {showBodyTab && (
            <button
              type="button"
              onClick={() => setActiveTab('body')}
              className={`
                py-2 px-1 border-b-2 text-sm font-medium transition-colors
                ${
                  activeTab === 'body'
                    ? 'border-primary-600 text-primary-600'
                    : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300'
                }
              `}
            >
              Body
              {body && (
                <span className="ml-1.5 px-1.5 py-0.5 text-xs bg-green-100 dark:bg-green-900/30 text-green-700 dark:text-green-400 rounded-full">
                  Set
                </span>
              )}
            </button>
          )}
        </nav>
      </div>

      {/* Tab Content */}
      <div className="min-h-[200px]">
        {/* Query Params Tab */}
        {activeTab === 'params' && (
          <div className="space-y-2">
            {queryParams.map((param, index) => (
              <div key={index} className="flex items-center gap-2">
                <input
                  aria-label={label(
                    'testing.enableQueryParameter',
                    'Enable query parameter {{index}}',
                    {
                      index: index + 1,
                    }
                  )}
                  type="checkbox"
                  checked={param.enabled}
                  onChange={(e) => updateQueryParam(index, 'enabled', e.target.checked)}
                  disabled={disabled}
                  className="h-4 w-4 rounded border-neutral-300 dark:border-neutral-600 text-primary-600 focus:ring-primary-500"
                />
                <input
                  aria-label={label('testing.queryParameterKey', 'Query parameter key {{index}}', {
                    index: index + 1,
                  })}
                  type="text"
                  value={param.key}
                  onChange={(e) => updateQueryParam(index, 'key', e.target.value)}
                  placeholder="Key"
                  disabled={disabled}
                  className="flex-1 px-3 py-1.5 border border-neutral-300 dark:border-neutral-600 rounded-lg text-sm focus:ring-2 focus:ring-primary-500 focus:border-primary-500 disabled:bg-neutral-100 dark:disabled:bg-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
                <input
                  aria-label={label(
                    'testing.queryParameterValue',
                    'Query parameter value {{index}}',
                    {
                      index: index + 1,
                    }
                  )}
                  type={
                    isSensitiveName(param.key) && !shown.includes(`param-${index}`)
                      ? 'password'
                      : 'text'
                  }
                  autoComplete="off"
                  value={param.value}
                  onChange={(e) => updateQueryParam(index, 'value', e.target.value)}
                  placeholder="Value"
                  disabled={disabled}
                  className="flex-1 px-3 py-1.5 border border-neutral-300 dark:border-neutral-600 rounded-lg text-sm focus:ring-2 focus:ring-primary-500 focus:border-primary-500 disabled:bg-neutral-100 dark:disabled:bg-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
                {isSensitiveName(param.key) && (
                  <ShowValueButton
                    index={index + 1}
                    visible={shown.includes(`param-${index}`)}
                    onToggle={() => toggleShown(`param-${index}`)}
                  />
                )}
                <button
                  type="button"
                  aria-label={`Remove parameter ${index + 1}`}
                  onClick={() => removeQueryParam(index)}
                  disabled={disabled}
                  className="p-1.5 text-muted hover:text-red-500 dark:hover:text-red-400 transition-colors disabled:opacity-50"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={addQueryParam}
              disabled={disabled}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              Add Parameter
            </button>
          </div>
        )}

        {/* Headers Tab */}
        {activeTab === 'headers' && (
          <div className="space-y-2">
            {headers.map((header, index) => (
              <div key={index} className="flex items-center gap-2">
                <input
                  aria-label={label('testing.enableHeader', 'Enable header {{index}}', {
                    index: index + 1,
                  })}
                  type="checkbox"
                  checked={header.enabled}
                  onChange={(e) => updateHeader(index, 'enabled', e.target.checked)}
                  disabled={disabled}
                  className="h-4 w-4 rounded border-neutral-300 dark:border-neutral-600 text-primary-600 focus:ring-primary-500"
                />
                <input
                  aria-label={label('testing.headerName', 'Header name {{index}}', {
                    index: index + 1,
                  })}
                  type="text"
                  value={header.key}
                  onChange={(e) => updateHeader(index, 'key', e.target.value)}
                  placeholder="Header name"
                  disabled={disabled}
                  className="flex-1 px-3 py-1.5 border border-neutral-300 dark:border-neutral-600 rounded-lg text-sm focus:ring-2 focus:ring-primary-500 focus:border-primary-500 disabled:bg-neutral-100 dark:disabled:bg-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
                <input
                  aria-label={label('testing.headerValue', 'Header value {{index}}', {
                    index: index + 1,
                  })}
                  type={
                    isSensitiveName(header.key) && !shown.includes(`header-${index}`)
                      ? 'password'
                      : 'text'
                  }
                  autoComplete="off"
                  value={header.value}
                  onChange={(e) => updateHeader(index, 'value', e.target.value)}
                  placeholder="Value"
                  disabled={disabled}
                  className="flex-1 px-3 py-1.5 border border-neutral-300 dark:border-neutral-600 rounded-lg text-sm focus:ring-2 focus:ring-primary-500 focus:border-primary-500 disabled:bg-neutral-100 dark:disabled:bg-neutral-700 dark:bg-neutral-800 dark:text-white"
                />
                {isSensitiveName(header.key) && (
                  <ShowValueButton
                    index={index + 1}
                    visible={shown.includes(`header-${index}`)}
                    onToggle={() => toggleShown(`header-${index}`)}
                  />
                )}
                <button
                  type="button"
                  aria-label={`Remove header ${index + 1}`}
                  onClick={() => removeHeader(index)}
                  disabled={disabled}
                  className="p-1.5 text-muted hover:text-red-500 dark:hover:text-red-400 transition-colors disabled:opacity-50"
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              </div>
            ))}
            <button
              type="button"
              onClick={addHeader}
              disabled={disabled}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors disabled:opacity-50"
            >
              <Plus className="h-4 w-4" />
              Add Header
            </button>
          </div>
        )}

        {/* Body Tab */}
        {activeTab === 'body' && showBodyTab && (
          <div className="space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-sm text-neutral-500 dark:text-neutral-400">
                Request Body (JSON)
              </span>
              <button
                type="button"
                onClick={() => {
                  try {
                    const formatted = JSON.stringify(JSON.parse(body), null, 2);
                    setBody(formatted);
                  } catch {
                    // Invalid JSON, ignore
                  }
                }}
                disabled={disabled || !body}
                className="text-xs text-primary-600 hover:text-primary-700 disabled:opacity-50"
              >
                Format JSON
              </button>
            </div>
            <textarea
              aria-label={label('testing.requestBody', 'Request body (JSON)')}
              value={body}
              onChange={(e) => setBody(e.target.value)}
              placeholder='{\n  "key": "value"\n}'
              disabled={disabled}
              rows={8}
              className="w-full px-3 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg font-mono text-sm focus:ring-2 focus:ring-primary-500 focus:border-primary-500 disabled:bg-neutral-100 dark:disabled:bg-neutral-700 disabled:cursor-not-allowed resize-y dark:bg-neutral-800 dark:text-white"
            />
          </div>
        )}
      </div>
    </form>
  );
}

function ShowValueButton(props: { index: number; visible: boolean; onToggle: () => void }) {
  const action = props.visible ? 'Hide' : 'Show';
  return (
    <button
      type="button"
      aria-label={`${action} value ${props.index}`}
      onClick={props.onToggle}
      className="px-1.5 text-xs font-medium text-neutral-600 dark:text-neutral-400 underline"
    >
      {action}
    </button>
  );
}

export default RequestBuilder;
