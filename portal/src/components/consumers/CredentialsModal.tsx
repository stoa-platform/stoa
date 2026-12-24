import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
/**
 * Consumer Credentials Modal
 *
 * One-time display of OAuth2 credentials after consumer registration.
 * The secret is only shown once — the user must copy it.
 *
 * Reference: CAB-1121 Phase 5
 */

import { useState } from 'react';
import { X, Copy, Check, AlertTriangle, Key, Terminal } from 'lucide-react';
import type { ConsumerCredentials } from '../../types';
import { SecretText } from '../common/SecretText';
import { shellQuote } from '../../utils/shell';
import { TokenExchangePanel } from './TokenExchangePanel';

interface CredentialsModalProps {
  isOpen: boolean;
  onClose: () => void;
  credentials: ConsumerCredentials;
  consumerName: string;
  tenantId?: string;
  consumerId?: string;
}

export function CredentialsModal({
  isOpen,
  onClose,
  credentials,
  consumerName,
  tenantId,
  consumerId,
}: CredentialsModalProps) {
  const [copiedField, setCopiedField] = useState<string | null>(null);
  const [copyFailed, setCopyFailed] = useState(false);

  const copyToClipboard = async (value: string, field: string) => {
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      setCopiedField(null);
      setCopyFailed(true);
      return;
    }
    setCopyFailed(false);
    setCopiedField(field);
    setTimeout(() => setCopiedField(null), 2000);
  };

  const curlSnippet = `curl -X POST ${shellQuote(credentials.token_endpoint)} \\
  --data-urlencode ${shellQuote(`grant_type=${credentials.grant_type}`)} \\
  --data-urlencode ${shellQuote(`client_id=${credentials.client_id}`)} \\
  --data-urlencode "client_secret=$STOA_CLIENT_SECRET"`;

  if (!isOpen) return null;

  return (
    <Modal onClose={onClose} className="fixed inset-0 z-50 overflow-y-auto">
      <div className="fixed inset-0 bg-black/50 transition-opacity" aria-hidden="true" />

      <div className="flex min-h-full items-center justify-center p-4">
        <div className="relative bg-white dark:bg-neutral-800 rounded-xl shadow-xl max-w-lg w-full">
          {/* Header */}
          <div className="flex items-center justify-between p-6 border-b border-neutral-200 dark:border-neutral-700">
            <div>
              <ModalTitle
                as="h2"
                className="text-xl font-semibold text-neutral-900 dark:text-white"
              >
                Consumer Credentials
              </ModalTitle>
              <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">{consumerName}</p>
            </div>
            <button
              aria-label="Close dialog"
              type="button"
              onClick={onClose}
              className="p-2 text-muted hover:text-neutral-600 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
            >
              <X className="h-5 w-5" />
            </button>
          </div>

          {/* Content */}
          <div className="p-6 space-y-4">
            {/* Warning */}
            <div className="flex items-start gap-2 p-3 bg-amber-50 dark:bg-amber-900/20 border border-amber-200 dark:border-amber-800 rounded-lg">
              <AlertTriangle className="h-5 w-5 text-amber-500 mt-0.5 flex-shrink-0" />
              <div className="text-sm text-amber-700 dark:text-amber-300">
                <strong>Save these credentials now.</strong> The client secret will not be shown
                again. Store it securely.
              </div>
            </div>

            {copyFailed && (
              <p role="alert" className="text-sm text-red-700 dark:text-red-400">
                Could not copy. Show the value and copy it manually.
              </p>
            )}

            {/* Client ID */}
            <CredentialField
              label="Client ID"
              value={credentials.client_id}
              fieldKey="client_id"
              copiedField={copiedField}
              onCopy={copyToClipboard}
            />

            {/* Client Secret */}
            <CredentialField
              label="Client Secret"
              value={credentials.client_secret}
              fieldKey="client_secret"
              secret
              copiedField={copiedField}
              onCopy={copyToClipboard}
            />

            {/* Token Endpoint */}
            <CredentialField
              label="Token Endpoint"
              value={credentials.token_endpoint}
              fieldKey="token_endpoint"
              copiedField={copiedField}
              onCopy={copyToClipboard}
            />

            {/* Grant Type */}
            <div>
              <span className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                Grant Type
              </span>
              <div className="px-4 py-2 bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-lg font-mono text-sm text-neutral-700 dark:text-neutral-300">
                {credentials.grant_type}
              </div>
            </div>

            {/* cURL snippet */}
            <div>
              <div className="flex items-center gap-2 mb-1">
                <Terminal className="h-4 w-4 text-neutral-500 dark:text-neutral-400" />
                <span className="text-sm font-medium text-neutral-700 dark:text-neutral-300">
                  Quick Test
                </span>
              </div>
              <div className="relative">
                <pre className="px-4 py-3 bg-neutral-900 dark:bg-neutral-950 text-green-400 text-xs rounded-lg overflow-x-auto">
                  {curlSnippet}
                </pre>
                <button
                  type="button"
                  onClick={() => copyToClipboard(curlSnippet, 'curl')}
                  className="absolute top-2 right-2 p-1.5 bg-neutral-700 hover:bg-neutral-600 rounded text-neutral-300 transition-colors"
                  title="Copy cURL command"
                >
                  {copiedField === 'curl' ? (
                    <Check className="h-3.5 w-3.5 text-green-400" />
                  ) : (
                    <Copy className="h-3.5 w-3.5" />
                  )}
                </button>
              </div>
            </div>
          </div>

          {/* Token Exchange Section */}
          {tenantId && consumerId && (
            <div className="px-6 pb-4 border-t border-neutral-200 dark:border-neutral-700 pt-4">
              <TokenExchangePanel
                tenantId={tenantId}
                consumerId={consumerId}
                consumerName={consumerName}
              />
            </div>
          )}

          {/* Footer */}
          <div className="flex justify-end p-6 border-t border-neutral-200 dark:border-neutral-700">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 bg-primary-600 text-white text-sm font-medium rounded-lg hover:bg-primary-700 transition-colors"
            >
              Done
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}

function CredentialField({
  label,
  value,
  fieldKey,
  secret = false,
  copiedField,
  onCopy,
}: {
  label: string;
  value: string;
  fieldKey: string;
  secret?: boolean;
  copiedField: string | null;
  onCopy: (value: string, field: string) => void;
}) {
  return (
    <div>
      <span className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
        {label}
      </span>
      <div className="flex items-center gap-2">
        <div className="flex-1 flex items-center gap-2 px-4 py-2 bg-neutral-50 dark:bg-neutral-900 border border-neutral-200 dark:border-neutral-700 rounded-lg font-mono text-sm">
          <Key className="h-4 w-4 text-muted flex-shrink-0" />
          <span className="flex-1 truncate text-neutral-700 dark:text-neutral-300">
            {secret ? <SecretText value={value} label={label} /> : value}
          </span>
        </div>
        <button
          onClick={() => onCopy(value, fieldKey)}
          className="p-2 text-neutral-500 hover:text-neutral-700 dark:text-neutral-400 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors"
          title={`Copy ${label}`}
        >
          {copiedField === fieldKey ? (
            <Check className="h-5 w-5 text-green-500" />
          ) : (
            <Copy className="h-5 w-5" />
          )}
        </button>
      </div>
    </div>
  );
}

export default CredentialsModal;
