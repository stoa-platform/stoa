/**
 * Response Viewer Component
 *
 * Displays API response with status, headers, body, and timing information.
 */

import { useEffect, useState } from 'react';
import {
  CheckCircle,
  XCircle,
  Clock,
  Copy,
  Check,
  ChevronDown,
  ChevronRight,
  FileJson,
  AlertTriangle,
} from 'lucide-react';
import { SecretText } from '../common/SecretText';
import { isSensitiveName } from './http';

export interface ResponseData {
  status: number;
  statusText: string;
  headers: Record<string, string>;
  body: unknown;
  rawBody?: string;
  /** Bytes read, when the body itself is not kept (binary) */
  size?: number;
  notice?: string;
  timing: {
    total: number;
    dns?: number;
    tcp?: number;
    ttfb?: number;
  };
  error?: string;
}

interface ResponseViewerProps {
  response: ResponseData | null;
  isLoading?: boolean;
}

const STATUS_COLORS: Record<string, { bg: string; text: string; icon: typeof CheckCircle }> = {
  '2xx': {
    bg: 'bg-green-100 dark:bg-green-900/30',
    text: 'text-green-700 dark:text-green-400',
    icon: CheckCircle,
  },
  '3xx': {
    bg: 'bg-blue-100 dark:bg-blue-900/30',
    text: 'text-blue-700 dark:text-blue-400',
    icon: CheckCircle,
  },
  '4xx': {
    bg: 'bg-amber-100 dark:bg-amber-900/30',
    text: 'text-amber-700 dark:text-amber-400',
    icon: AlertTriangle,
  },
  '5xx': {
    bg: 'bg-red-100 dark:bg-red-900/30',
    text: 'text-red-700 dark:text-red-400',
    icon: XCircle,
  },
  default: {
    bg: 'bg-neutral-100 dark:bg-neutral-700',
    text: 'text-neutral-700 dark:text-neutral-300',
    icon: AlertTriangle,
  },
};

function getStatusColor(status: number) {
  if (status >= 200 && status < 300) return STATUS_COLORS['2xx'];
  if (status >= 300 && status < 400) return STATUS_COLORS['3xx'];
  if (status >= 400 && status < 500) return STATUS_COLORS['4xx'];
  if (status >= 500) return STATUS_COLORS['5xx'];
  return STATUS_COLORS['default'];
}

function formatTiming(ms: number): string {
  if (ms < 1000) return `${ms.toFixed(0)}ms`;
  return `${(ms / 1000).toFixed(2)}s`;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function copyWithFallback(text: string): boolean {
  let textarea: HTMLTextAreaElement | undefined;
  try {
    textarea = document.createElement('textarea');
    textarea.value = text;
    document.body.appendChild(textarea);
    textarea.select();
    return document.execCommand('copy');
  } catch {
    return false;
  } finally {
    textarea?.remove();
  }
}

export function ResponseViewer({ response, isLoading }: ResponseViewerProps) {
  const [activeTab, setActiveTab] = useState<'body' | 'headers'>('body');
  const [showRawBody, setShowRawBody] = useState(false);
  const [copyStatus, setCopyStatus] = useState<'idle' | 'copying' | 'copied' | 'error'>('idle');
  const [headersExpanded, setHeadersExpanded] = useState(true);

  useEffect(() => {
    setCopyStatus('idle');
  }, [response]);

  useEffect(() => {
    if (copyStatus !== 'copied') return;
    const timer = setTimeout(() => setCopyStatus('idle'), 2000);
    return () => clearTimeout(timer);
  }, [copyStatus]);

  if (isLoading) {
    return (
      <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 p-8">
        <div className="flex flex-col items-center justify-center">
          <div className="w-8 h-8 border-2 border-primary-600 border-t-transparent rounded-full animate-spin mb-4" />
          <p className="text-neutral-500 dark:text-neutral-400">Sending request...</p>
        </div>
      </div>
    );
  }

  if (!response) {
    return (
      <div className="bg-neutral-50 dark:bg-neutral-900 rounded-lg border border-neutral-200 dark:border-neutral-700 border-dashed p-8">
        <div className="flex flex-col items-center justify-center text-center">
          <FileJson className="h-12 w-12 text-neutral-300 dark:text-neutral-600 mb-4" />
          <h3 className="text-lg font-medium text-neutral-900 dark:text-white mb-1">
            No Response Yet
          </h3>
          <p className="text-sm text-neutral-500 dark:text-neutral-400">
            Configure your request above and click Send to see the response
          </p>
        </div>
      </div>
    );
  }

  const statusColor = getStatusColor(response.status);
  const StatusIcon = statusColor.icon;

  const bodyString =
    typeof response.body === 'string' ? response.body : JSON.stringify(response.body, null, 2);

  const bodySize = response.size ?? new Blob([response.rawBody ?? bodyString]).size;

  const copyToClipboard = async () => {
    const text = showRawBody ? (response.rawBody ?? bodyString) : bodyString;
    setCopyStatus('copying');
    try {
      await navigator.clipboard.writeText(text);
      setCopyStatus('copied');
    } catch {
      setCopyStatus(copyWithFallback(text) ? 'copied' : 'error');
    }
  };

  return (
    <div className="bg-white dark:bg-neutral-800 rounded-lg border border-neutral-200 dark:border-neutral-700 overflow-hidden">
      {/* Status Bar */}
      <div className="flex items-center justify-between px-4 py-3 border-b border-neutral-200 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900">
        <div className="flex items-center gap-4">
          {/* Status */}
          <div className={`flex items-center gap-2 px-3 py-1.5 rounded-lg ${statusColor.bg}`}>
            <StatusIcon className={`h-4 w-4 ${statusColor.text}`} />
            <span className={`font-semibold ${statusColor.text}`}>{response.status}</span>
            <span className={`text-sm ${statusColor.text}`}>{response.statusText}</span>
          </div>

          {/* Timing */}
          <div className="flex items-center gap-1.5 text-neutral-500 dark:text-neutral-400">
            <Clock className="h-4 w-4" />
            <span className="text-sm font-medium">{formatTiming(response.timing.total)}</span>
          </div>

          {/* Size */}
          <div className="text-sm text-neutral-500 dark:text-neutral-400">
            {formatBytes(bodySize)}
          </div>
        </div>

        {/* Copy Button */}
        <button
          type="button"
          onClick={copyToClipboard}
          disabled={copyStatus === 'copying'}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
        >
          {copyStatus === 'copied' ? (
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

      {copyStatus === 'error' && (
        <p role="alert" className="px-4 py-2 text-sm text-red-700 dark:text-red-400">
          Could not copy the response. Select the text and copy it manually.
        </p>
      )}

      {/* Error Message */}
      {response.error && (
        <div className="px-4 py-3 bg-red-50 dark:bg-red-900/20 border-b border-red-100 dark:border-red-800">
          <div className="flex items-start gap-2">
            <XCircle className="h-5 w-5 text-red-500 mt-0.5 flex-shrink-0" />
            <div>
              <p className="font-medium text-red-800 dark:text-red-400">Request Failed</p>
              <p className="text-sm text-red-600 dark:text-red-400 mt-1">{response.error}</p>
            </div>
          </div>
        </div>
      )}

      {response.notice && (
        <p role="status" className="px-4 py-2 text-sm text-amber-700 dark:text-amber-400">
          {response.notice}
        </p>
      )}

      {/* Tabs */}
      <div className="border-b border-neutral-200 dark:border-neutral-700">
        <nav className="flex gap-4 px-4">
          <button
            onClick={() => setActiveTab('body')}
            className={`
              py-3 px-1 border-b-2 text-sm font-medium transition-colors
              ${
                activeTab === 'body'
                  ? 'border-primary-600 text-primary-600'
                  : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300'
              }
            `}
          >
            Body
          </button>
          <button
            onClick={() => setActiveTab('headers')}
            className={`
              py-3 px-1 border-b-2 text-sm font-medium transition-colors
              ${
                activeTab === 'headers'
                  ? 'border-primary-600 text-primary-600'
                  : 'border-transparent text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-300'
              }
            `}
          >
            Headers
            <span className="ml-1.5 px-1.5 py-0.5 text-xs bg-neutral-100 dark:bg-neutral-700 rounded-full">
              {Object.keys(response.headers).length}
            </span>
          </button>
        </nav>
      </div>

      {/* Tab Content */}
      <div className="max-h-[500px] overflow-auto">
        {/* Body Tab */}
        {activeTab === 'body' && (
          <div className="relative">
            {/* View Toggle */}
            <div className="absolute top-2 right-2 z-10">
              <button
                onClick={() => setShowRawBody(!showRawBody)}
                className="px-2 py-1 text-xs bg-neutral-100 dark:bg-neutral-700 hover:bg-neutral-200 dark:hover:bg-neutral-600 rounded transition-colors"
              >
                {showRawBody ? 'Pretty' : 'Raw'}
              </button>
            </div>

            {showRawBody ? (
              <pre className="p-4 text-sm font-mono text-neutral-800 dark:text-neutral-200 whitespace-pre-wrap break-all">
                {response.rawBody ?? bodyString}
              </pre>
            ) : (
              <pre className="p-4 text-sm font-mono overflow-x-auto">
                <code className="language-json">{bodyString}</code>
              </pre>
            )}
          </div>
        )}

        {/* Headers Tab */}
        {activeTab === 'headers' && (
          <div className="p-4">
            <button
              onClick={() => setHeadersExpanded(!headersExpanded)}
              className="flex items-center gap-2 text-sm font-medium text-neutral-700 dark:text-neutral-300 hover:text-neutral-900 dark:hover:text-white mb-3"
            >
              {headersExpanded ? (
                <ChevronDown className="h-4 w-4" />
              ) : (
                <ChevronRight className="h-4 w-4" />
              )}
              Response Headers ({Object.keys(response.headers).length})
            </button>

            {headersExpanded && (
              <div className="space-y-1">
                {Object.entries(response.headers).map(([key, value]) => (
                  <div
                    key={key}
                    className="flex items-start py-1.5 px-2 hover:bg-neutral-50 dark:hover:bg-neutral-800 rounded text-sm"
                  >
                    <span className="font-medium text-neutral-700 dark:text-neutral-300 w-48 flex-shrink-0">
                      {key}:
                    </span>
                    <span className="text-neutral-600 dark:text-neutral-400 font-mono break-all">
                      {isSensitiveName(key) ? <SecretText value={value} label={key} /> : value}
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Timing Details */}
      {response.timing && (response.timing.dns || response.timing.tcp || response.timing.ttfb) && (
        <div className="px-4 py-3 border-t border-neutral-200 dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-900">
          <div className="flex items-center gap-6 text-xs text-neutral-500 dark:text-neutral-400">
            <span className="font-medium text-neutral-700 dark:text-neutral-300">Timing:</span>
            {response.timing.dns !== undefined && (
              <span>DNS: {formatTiming(response.timing.dns)}</span>
            )}
            {response.timing.tcp !== undefined && (
              <span>TCP: {formatTiming(response.timing.tcp)}</span>
            )}
            {response.timing.ttfb !== undefined && (
              <span>TTFB: {formatTiming(response.timing.ttfb)}</span>
            )}
            <span className="font-medium">Total: {formatTiming(response.timing.total)}</span>
          </div>
        </div>
      )}
    </div>
  );
}

export default ResponseViewer;
