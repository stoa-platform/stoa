import {
  Field,
  FieldLabel,
  FieldInput,
  FieldTextarea,
  FieldSelect,
  Form,
  FormError,
} from '@stoa/shared/components/Field';
import { Modal, ModalTitle } from '@stoa/shared/components/Modal';
import { useId, useState } from 'react';
import { X } from 'lucide-react';
import { externalMcpServersService } from '../../services/externalMcpServersApi';
import { MASKED_CONNECTOR_VALUE } from '../../types';
import type {
  ExternalMCPServerCreate,
  ExternalMCPServerUpdate,
  ExternalMCPServer,
  ExternalMCPTransport,
  ExternalMCPAuthType,
} from '../../types';
import { errorMessage } from '../../utils/errors';

interface ExternalMCPServerModalProps {
  server?: ExternalMCPServer;
  onClose: () => void;
  onSubmit: (data: ExternalMCPServerCreate | ExternalMCPServerUpdate) => Promise<void>;
}

const transportOptions: { value: ExternalMCPTransport; label: string; description: string }[] = [
  { value: 'sse', label: 'SSE', description: 'Server-Sent Events (Claude Desktop compatible)' },
  { value: 'http', label: 'HTTP', description: 'HTTP JSON-RPC' },
  { value: 'websocket', label: 'WebSocket', description: 'WebSocket transport' },
];

const authTypeOptions: { value: ExternalMCPAuthType; label: string; description: string }[] = [
  { value: 'none', label: 'None', description: 'No authentication required' },
  { value: 'api_key', label: 'API Key', description: 'API key in request header' },
  { value: 'bearer_token', label: 'Bearer Token', description: 'Bearer token authentication' },
  { value: 'oauth2', label: 'OAuth2', description: 'OAuth2 client credentials flow' },
];

export function ExternalMCPServerModal({ server, onClose, onSubmit }: ExternalMCPServerModalProps) {
  const formId = useId();
  const isEdit = !!server;
  const maskedBaseUrl = server?.base_url.includes(MASKED_CONNECTOR_VALUE)
    ? server.base_url
    : undefined;

  const [formData, setFormData] = useState<ExternalMCPServerCreate>({
    name: server?.name || '',
    display_name: server?.display_name || '',
    description: server?.description || '',
    icon: server?.icon || '',
    base_url: maskedBaseUrl ? '' : (server?.base_url ?? ''),
    transport: server?.transport || 'sse',
    auth_type: server?.auth_type || 'none',
    tool_prefix: server?.tool_prefix || '',
    credentials: {},
  });
  const credentialsConfigured = server?.has_credentials && server.auth_type === formData.auth_type;

  const [credentialApiKey, setCredentialApiKey] = useState('');
  const [credentialBearerToken, setCredentialBearerToken] = useState('');
  const [credentialOAuth2, setCredentialOAuth2] = useState({
    client_id: '',
    client_secret: '',
    token_url: '',
    scope: '',
  });

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [testResult, setTestResult] = useState<{ success: boolean; message: string } | null>(null);
  const [testing, setTesting] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (formData.base_url.includes(MASKED_CONNECTOR_VALUE)) {
      setError('Enter the full base URL.');
      return;
    }
    setLoading(true);
    setError(null);

    try {
      // Build credentials based on auth type
      let credentials = undefined;
      if (formData.auth_type === 'api_key' && credentialApiKey) {
        credentials = { api_key: credentialApiKey };
      } else if (formData.auth_type === 'bearer_token' && credentialBearerToken) {
        credentials = { bearer_token: credentialBearerToken };
      } else if (formData.auth_type === 'oauth2' && credentialOAuth2.client_id) {
        credentials = { oauth2: credentialOAuth2 };
      }

      const submitData = {
        ...formData,
        credentials,
      };

      if (server) {
        const { base_url, ...update } = submitData;
        await onSubmit({
          ...update,
          base_url: base_url && base_url !== server.base_url ? base_url : undefined,
        });
      } else {
        await onSubmit(submitData);
      }
    } catch (err) {
      setError(errorMessage(err) || 'Failed to save server');
    } finally {
      setLoading(false);
    }
  };

  const handleTestConnection = async () => {
    if (!server) return;

    setTesting(true);
    setTestResult(null);

    try {
      const result = await externalMcpServersService.testConnection(server.id);
      setTestResult({
        success: result.success,
        message: result.success
          ? `Connected! ${result.tools_discovered !== undefined ? `Found ${result.tools_discovered} tools.` : ''} Latency: ${result.latency_ms}ms`
          : `Failed: ${result.error}`,
      });
    } catch (err) {
      setTestResult({
        success: false,
        message: errorMessage(err) || 'Connection test failed',
      });
    } finally {
      setTesting(false);
    }
  };

  return (
    <Modal
      onClose={onClose}
      className="fixed inset-0 bg-black bg-opacity-50 flex items-center justify-center z-50 p-4"
    >
      <div className="bg-white dark:bg-neutral-800 rounded-lg shadow-xl w-full max-w-2xl max-h-[90vh] overflow-hidden flex flex-col">
        {/* Header */}
        <div className="flex justify-between items-center px-6 py-4 border-b dark:border-neutral-700">
          <ModalTitle as="h2" className="text-lg font-semibold text-neutral-900 dark:text-white">
            {isEdit ? 'Edit External MCP Server' : 'Add External MCP Server'}
          </ModalTitle>
          <button
            aria-label="Close dialog"
            type="button"
            onClick={onClose}
            className="text-muted hover:text-neutral-600 dark:hover:text-neutral-300"
          >
            <X className="h-5 w-5" />
          </button>
        </div>

        {/* Form */}
        <Form
          id={formId}
          error={error}
          onSubmit={handleSubmit}
          className="flex-1 overflow-y-auto p-6 space-y-5"
        >
          {/* Error Alert */}
          {error && (
            <FormError className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg text-sm">
              {error}
            </FormError>
          )}

          {/* Name */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Name <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldInput
              type="text"
              value={formData.name}
              onChange={(e) => setFormData({ ...formData, name: e.target.value })}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder="linear"
              required
              disabled={isEdit}
              pattern="^[a-z][a-z0-9-_]*$"
              title="Lowercase letters, numbers, hyphens, and underscores. Must start with a letter."
            />
            <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-1">
              Unique identifier (slug). Used for tool prefixes.
            </p>
          </Field>

          {/* Display Name */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Display Name <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldInput
              type="text"
              value={formData.display_name}
              onChange={(e) => setFormData({ ...formData, display_name: e.target.value })}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder="Linear"
              required
            />
          </Field>

          {/* Description */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Description
            </FieldLabel>
            <FieldTextarea
              value={formData.description || ''}
              onChange={(e) => setFormData({ ...formData, description: e.target.value })}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              rows={2}
              placeholder="Issue tracking for modern software teams"
            />
          </Field>

          {/* Base URL */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Base URL {!maskedBaseUrl && <span className="text-red-500">*</span>}
            </FieldLabel>
            <FieldInput
              type="url"
              value={formData.base_url}
              onChange={(e) => setFormData({ ...formData, base_url: e.target.value })}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder={maskedBaseUrl ?? 'https://mcp.linear.app/sse'}
              required={!maskedBaseUrl}
            />
          </Field>

          {/* Transport */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Transport
            </FieldLabel>
            <FieldSelect
              value={formData.transport}
              onChange={(e) =>
                setFormData({ ...formData, transport: e.target.value as ExternalMCPTransport })
              }
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            >
              {transportOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label} - {opt.description}
                </option>
              ))}
            </FieldSelect>
          </Field>

          {/* Auth Type */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Authentication
            </FieldLabel>
            <FieldSelect
              value={formData.auth_type}
              onChange={(e) =>
                setFormData({ ...formData, auth_type: e.target.value as ExternalMCPAuthType })
              }
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            >
              {authTypeOptions.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label} - {opt.description}
                </option>
              ))}
            </FieldSelect>
          </Field>

          {/* Credentials - API Key */}
          {formData.auth_type === 'api_key' && (
            <Field>
              <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                API Key
              </FieldLabel>
              <FieldInput
                type="password"
                value={credentialApiKey}
                onChange={(e) => setCredentialApiKey(e.target.value)}
                className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                placeholder={credentialsConfigured ? MASKED_CONNECTOR_VALUE : 'Enter API key'}
              />
              <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-1">
                Encrypted at rest. Leave empty to keep existing.
              </p>
            </Field>
          )}

          {/* Credentials - Bearer Token */}
          {formData.auth_type === 'bearer_token' && (
            <Field>
              <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
                Bearer Token
              </FieldLabel>
              <FieldInput
                type="password"
                value={credentialBearerToken}
                onChange={(e) => setCredentialBearerToken(e.target.value)}
                className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                placeholder={credentialsConfigured ? MASKED_CONNECTOR_VALUE : 'Enter bearer token'}
              />
              <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-1">
                Encrypted at rest. Leave empty to keep existing.
              </p>
            </Field>
          )}

          {/* Credentials - OAuth2 */}
          {formData.auth_type === 'oauth2' && (
            <div className="space-y-3 p-4 bg-neutral-50 dark:bg-neutral-700 rounded-lg">
              <h4 className="text-sm font-medium text-neutral-700 dark:text-neutral-300">
                OAuth2 Configuration
              </h4>
              <Field>
                <FieldLabel className="block text-xs text-neutral-600 dark:text-neutral-400 mb-1">
                  Client ID
                </FieldLabel>
                <FieldInput
                  type="text"
                  value={credentialOAuth2.client_id}
                  onChange={(e) =>
                    setCredentialOAuth2({ ...credentialOAuth2, client_id: e.target.value })
                  }
                  className="w-full border border-neutral-300 dark:border-neutral-600 rounded px-3 py-2 text-sm bg-white dark:bg-neutral-600 dark:text-white"
                  placeholder={credentialsConfigured ? MASKED_CONNECTOR_VALUE : 'Client ID'}
                />
              </Field>
              <Field>
                <FieldLabel className="block text-xs text-neutral-600 dark:text-neutral-400 mb-1">
                  Client Secret
                </FieldLabel>
                <FieldInput
                  type="password"
                  value={credentialOAuth2.client_secret}
                  onChange={(e) =>
                    setCredentialOAuth2({ ...credentialOAuth2, client_secret: e.target.value })
                  }
                  className="w-full border border-neutral-300 dark:border-neutral-600 rounded px-3 py-2 text-sm bg-white dark:bg-neutral-600 dark:text-white"
                  placeholder={credentialsConfigured ? MASKED_CONNECTOR_VALUE : 'Client Secret'}
                />
              </Field>
              <Field>
                <FieldLabel className="block text-xs text-neutral-600 dark:text-neutral-400 mb-1">
                  Token URL
                </FieldLabel>
                <FieldInput
                  type="url"
                  value={credentialOAuth2.token_url}
                  onChange={(e) =>
                    setCredentialOAuth2({ ...credentialOAuth2, token_url: e.target.value })
                  }
                  className="w-full border border-neutral-300 dark:border-neutral-600 rounded px-3 py-2 text-sm bg-white dark:bg-neutral-600 dark:text-white"
                  placeholder="https://auth.example.com/oauth/token"
                />
              </Field>
              <Field>
                <FieldLabel className="block text-xs text-neutral-600 dark:text-neutral-400 mb-1">
                  Scope (optional)
                </FieldLabel>
                <FieldInput
                  type="text"
                  value={credentialOAuth2.scope}
                  onChange={(e) =>
                    setCredentialOAuth2({ ...credentialOAuth2, scope: e.target.value })
                  }
                  className="w-full border border-neutral-300 dark:border-neutral-600 rounded px-3 py-2 text-sm bg-white dark:bg-neutral-600 dark:text-white"
                  placeholder="read write"
                />
              </Field>
            </div>
          )}

          {/* Tool Prefix */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Tool Prefix
            </FieldLabel>
            <FieldInput
              type="text"
              value={formData.tool_prefix || ''}
              onChange={(e) => setFormData({ ...formData, tool_prefix: e.target.value })}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder={formData.name || 'linear'}
            />
            <p className="text-xs text-neutral-500 dark:text-neutral-400 mt-1">
              Tools will be named:{' '}
              <code className="bg-neutral-100 dark:bg-neutral-700 px-1 rounded">
                {formData.tool_prefix || formData.name || 'prefix'}__tool_name
              </code>
            </p>
          </Field>

          {/* Icon URL */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Icon URL
            </FieldLabel>
            <FieldInput
              type="url"
              value={formData.icon || ''}
              onChange={(e) => setFormData({ ...formData, icon: e.target.value })}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
              placeholder="https://example.com/icon.png"
            />
          </Field>

          {/* Test Connection Result */}
          {testResult && (
            <div
              className={`px-4 py-3 rounded-lg text-sm ${testResult.success ? 'bg-green-50 text-green-700 dark:bg-green-900/20 dark:text-green-400' : 'bg-red-50 text-red-700 dark:bg-red-900/20 dark:text-red-400'}`}
            >
              {testResult.message}
            </div>
          )}
        </Form>

        {/* Footer */}
        <div className="flex justify-between items-center px-6 py-4 border-t dark:border-neutral-700 bg-neutral-50 dark:bg-neutral-800">
          <div>
            {isEdit && (
              <button
                type="button"
                onClick={handleTestConnection}
                disabled={testing}
                className="px-4 py-2 text-sm border border-neutral-300 rounded-lg hover:bg-white disabled:opacity-50"
              >
                {testing ? 'Testing...' : 'Test Connection'}
              </button>
            )}
          </div>
          <div className="flex gap-3">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 border border-neutral-300 dark:border-neutral-600 rounded-lg hover:bg-white dark:hover:bg-neutral-700 dark:text-neutral-300"
            >
              Cancel
            </button>
            <button
              type="submit"
              form={formId}
              disabled={loading}
              className="px-4 py-2 bg-blue-600 text-white rounded-lg hover:bg-blue-700 disabled:opacity-50"
            >
              {loading ? 'Saving...' : isEdit ? 'Update Server' : 'Create Server'}
            </button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
