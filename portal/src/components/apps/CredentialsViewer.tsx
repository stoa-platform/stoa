/**
 * Credentials Viewer Component
 *
 * Displays and manages application credentials (Client ID / Client Secret).
 */

import { useRef, useState } from 'react';
import { Eye, EyeOff, Copy, Check, RefreshCw, AlertTriangle, Key } from 'lucide-react';

interface CredentialsViewerProps {
  clientId: string;
  clientSecret?: string | null;
  onRegenerateSecret?: () => Promise<string | undefined>;
  isRegenerating?: boolean;
  showSecretOnce?: boolean; // For newly created apps where secret is shown once
  labels?: { id?: string; secret?: string }; // Custom labels (e.g., for API Key profile)
}

export function CredentialsViewer({
  clientId,
  clientSecret,
  onRegenerateSecret,
  isRegenerating = false,
  showSecretOnce = false,
  labels,
}: CredentialsViewerProps) {
  const [showSecret, setShowSecret] = useState(showSecretOnce);
  const [copyStatus, setCopyStatus] = useState<'id' | 'secret' | 'error' | null>(null);
  const copyAttempt = useRef(0);
  const [showRegenerateConfirm, setShowRegenerateConfirm] = useState(false);
  const [newSecret, setNewSecret] = useState<string | null>(null);

  const copyToClipboard = async (value: string, field: 'id' | 'secret') => {
    const attempt = ++copyAttempt.current;
    setCopyStatus(null);

    try {
      const clipboard = navigator.clipboard;
      if (typeof clipboard?.writeText !== 'function') {
        setCopyStatus('error');
        return;
      }

      await clipboard.writeText(value);
      if (attempt !== copyAttempt.current) return;

      setCopyStatus(field);
      setTimeout(() => {
        if (attempt === copyAttempt.current) setCopyStatus(null);
      }, 2000);
    } catch {
      if (attempt === copyAttempt.current) setCopyStatus('error');
    }
  };

  const handleRegenerateSecret = async () => {
    if (onRegenerateSecret) {
      const secret = await onRegenerateSecret();
      if (secret) {
        setNewSecret(secret);
        setShowSecret(true);
      }
      setShowRegenerateConfirm(false);
    }
  };

  const displaySecret = newSecret || clientSecret;
  const maskedSecret = displaySecret ? '••••••••••••••••••••••••••••••••' : null;

  return (
    <div className="space-y-4">
      {/* Client ID */}
      <div>
        <span
          id="client-id-label"
          className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1"
        >
          {labels?.id || 'Client ID'}
        </span>
        <div className="flex items-center gap-2">
          <div
            className="flex-1 flex items-center gap-2 px-4 py-2 bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-lg font-mono text-sm dark:text-white"
            aria-labelledby="client-id-label"
          >
            <Key className="h-4 w-4 text-muted" aria-hidden="true" />
            <span className="flex-1 truncate">{clientId}</span>
          </div>
          <button
            onClick={() => copyToClipboard(clientId, 'id')}
            className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
            title="Copy Client ID"
          >
            {copyStatus === 'id' ? (
              <Check className="h-5 w-5 text-green-500" />
            ) : (
              <Copy className="h-5 w-5" />
            )}
          </button>
        </div>
      </div>

      {/* Client Secret */}
      <div>
        <span
          id="client-secret-label"
          className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1"
        >
          {labels?.secret || 'Client Secret'}
        </span>
        {displaySecret ? (
          <div className="space-y-2">
            <div className="flex items-center gap-2">
              <div className="flex-1 flex items-center gap-2 px-4 py-2 bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-lg font-mono text-sm dark:text-white">
                <Key className="h-4 w-4 text-muted" />
                <span className="flex-1 truncate">{showSecret ? displaySecret : maskedSecret}</span>
              </div>
              <button
                onClick={() => setShowSecret(!showSecret)}
                className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
                title={showSecret ? 'Hide secret' : 'Show secret'}
              >
                {showSecret ? <EyeOff className="h-5 w-5" /> : <Eye className="h-5 w-5" />}
              </button>
              <button
                onClick={() => copyToClipboard(displaySecret, 'secret')}
                className="p-2 text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
                title="Copy Client Secret"
              >
                {copyStatus === 'secret' ? (
                  <Check className="h-5 w-5 text-green-500" />
                ) : (
                  <Copy className="h-5 w-5" />
                )}
              </button>
            </div>

            {/* Warning for new secret */}
            {(showSecretOnce || newSecret) && (
              <div className="flex items-start gap-2 p-3 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg">
                <AlertTriangle className="h-5 w-5 text-amber-500 mt-0.5" />
                <div className="text-sm text-amber-700 dark:text-amber-400">
                  <strong>Important:</strong> This secret will only be shown once. Make sure to copy
                  and store it securely now.
                </div>
              </div>
            )}
          </div>
        ) : (
          <div className="flex items-center gap-2 px-4 py-2 bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-lg text-sm text-neutral-500 dark:text-neutral-400">
            <Key className="h-4 w-4 text-muted" />
            <span>Secret is hidden. Regenerate to get a new one.</span>
          </div>
        )}

        {copyStatus === 'error' && (
          <p role="alert" className="mt-2 text-sm text-red-600 dark:text-red-400">
            Could not copy to clipboard.
          </p>
        )}

        {/* Regenerate button */}
        {onRegenerateSecret && (
          <div className="mt-3">
            {!showRegenerateConfirm ? (
              <button
                onClick={() => setShowRegenerateConfirm(true)}
                disabled={isRegenerating}
                className="inline-flex items-center gap-2 text-sm text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white disabled:opacity-50"
              >
                <RefreshCw className={`h-4 w-4 ${isRegenerating ? 'animate-spin' : ''}`} />
                Regenerate Secret
              </button>
            ) : (
              <div className="p-4 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
                <div className="flex items-start gap-2 mb-3">
                  <AlertTriangle className="h-5 w-5 text-red-500 mt-0.5" />
                  <div>
                    <p className="text-sm font-medium text-red-800 dark:text-red-400">
                      Are you sure you want to regenerate the secret?
                    </p>
                    <p className="text-sm text-red-600 dark:text-red-400 mt-1">
                      This will invalidate the current secret. Any applications using it will stop
                      working.
                    </p>
                  </div>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={handleRegenerateSecret}
                    disabled={isRegenerating}
                    className="inline-flex items-center gap-2 px-3 py-1.5 bg-red-600 text-white text-sm font-medium rounded-lg hover:bg-red-700 disabled:opacity-50"
                  >
                    {isRegenerating ? (
                      <>
                        <RefreshCw className="h-4 w-4 animate-spin" />
                        Regenerating...
                      </>
                    ) : (
                      'Yes, Regenerate'
                    )}
                  </button>
                  <button
                    onClick={() => setShowRegenerateConfirm(false)}
                    disabled={isRegenerating}
                    className="px-3 py-1.5 text-sm font-medium text-neutral-700 dark:text-neutral-300 hover:bg-red-100 dark:hover:bg-red-900/30 rounded-lg disabled:opacity-50"
                  >
                    Cancel
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

export default CredentialsViewer;
