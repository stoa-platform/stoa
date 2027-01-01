import { Field, FieldLabel, FieldInput, FieldSelect } from '@stoa/shared/components/Field';
import { useState } from 'react';
import { apiService } from '../../services/api';
import type { GatewayType, GatewayInstanceCreate } from '../../types';

interface GatewayRegistrationFormProps {
  onCreated: () => void;
  onCancel: () => void;
}

function validAddress(value: string) {
  if (value.length > 500 || !/^https?:\/\/[^/]/i.test(value) || /[\s\\]/.test(value)) return false;
  try {
    const url = new URL(value);
    return !/^https?:\/\/[^/?#]*@/i.test(value) && !url.username && !url.password;
  } catch {
    return false;
  }
}

type RegistrationChoice = GatewayType | 'envoy';
const gatewayTypes: { value: RegistrationChoice; label: string }[] = [
  { value: 'webmethods', label: 'webMethods' },
  { value: 'kong', label: 'Kong' },
  { value: 'apigee', label: 'Apigee' },
  { value: 'aws_apigateway', label: 'AWS API Gateway' },
  { value: 'stoa', label: 'STOA' },
  { value: 'envoy', label: 'Envoy (via STOA Connect)' },
];

const environments = ['dev', 'staging', 'production'];

export function GatewayRegistrationForm({ onCreated, onCancel }: GatewayRegistrationFormProps) {
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [form, setForm] = useState({
    name: '',
    display_name: '',
    gateway_type: 'webmethods' as RegistrationChoice,
    target_gateway_url: '',
    environment: 'dev',
    base_url: '',
    tenant_id: '',
    capabilities: '',
    tags: '',
  });

  const handleChange = (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => {
    const { name, value } = e.target;
    setError(null);
    setForm((prev) => ({
      ...prev,
      [name]: value,
      ...(name === 'gateway_type' && { target_gateway_url: '' }),
    }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const envoy = form.gateway_type === 'envoy';
    const target = form.target_gateway_url.trim();
    if (envoy) {
      if ([form.name, form.display_name].some((v) => !v.trim() || v.trim().length > 255))
        return setError('Name and Display Name must each contain 1 to 255 characters.');
      if (form.tenant_id.trim().length > 255)
        return setError('Tenant ID cannot exceed 255 characters.');
      if (!environments.includes(form.environment)) return setError('Choose an environment.');
      if (!validAddress(form.base_url.trim()) || (target && !validAddress(target)))
        return setError(
          'Use HTTP or HTTPS URLs without credentials or spaces (maximum 500 characters each).'
        );
    }
    setSubmitting(true);
    setError(null);

    try {
      const payload: GatewayInstanceCreate = {
        name: envoy ? form.name.trim() : form.name,
        display_name: envoy ? form.display_name.trim() : form.display_name,
        ...(form.gateway_type === 'envoy'
          ? {
              gateway_type: 'stoa',
              deployment_mode: 'connect',
              topology: 'remote-agent',
              target_gateway_type: 'envoy',
              ...(target && { target_gateway_url: target }),
            }
          : { gateway_type: form.gateway_type }),
        environment: form.environment,
        base_url: envoy ? form.base_url.trim() : form.base_url,
        tenant_id: (envoy ? form.tenant_id.trim() : form.tenant_id) || undefined,
        capabilities: form.capabilities
          ? form.capabilities
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean)
          : [],
        tags: form.tags
          ? form.tags
              .split(',')
              .map((s) => s.trim())
              .filter(Boolean)
          : [],
        auth_config: {},
      };

      await apiService.createGatewayInstance(payload);
      onCreated();
    } catch (err: unknown) {
      if (envoy)
        return setError('Envoy registration failed. Check your settings and server support.');
      const axiosErr = err as { response?: { data?: { detail?: unknown } }; message?: unknown };
      const detail = axiosErr?.response?.data?.detail;
      const message: unknown = Array.isArray(detail) ? detail[0]?.msg : detail;
      const fallback =
        typeof axiosErr?.message === 'string' && axiosErr.message
          ? axiosErr.message
          : 'Failed to register gateway';
      setError(typeof message === 'string' && message ? message : fallback);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="bg-white dark:bg-neutral-800 rounded-lg shadow p-6">
      <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">
        Register Gateway Instance
      </h2>

      {error && (
        <div
          role="alert"
          className="bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 text-red-700 dark:text-red-400 px-4 py-3 rounded-lg mb-4"
        >
          {error}
        </div>
      )}

      <form
        noValidate={form.gateway_type === 'envoy'}
        onSubmit={handleSubmit}
        className="space-y-4"
      >
        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {/* Name */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Name <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldInput
              type="text"
              name="name"
              value={form.name}
              onChange={handleChange}
              required
              placeholder="webmethods-prod"
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
            <p className="text-xs text-muted mt-1">Unique identifier (lowercase, hyphens)</p>
          </Field>

          {/* Display Name */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Display Name <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldInput
              type="text"
              name="display_name"
              value={form.display_name}
              onChange={handleChange}
              required
              placeholder="webMethods Production"
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
          </Field>

          {/* Gateway Type */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Gateway Type <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldSelect
              name="gateway_type"
              value={form.gateway_type}
              onChange={handleChange}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            >
              {gatewayTypes.map((t) => (
                <option key={t.value} value={t.value}>
                  {t.label}
                </option>
              ))}
            </FieldSelect>
          </Field>

          {/* Environment */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Environment <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldSelect
              name="environment"
              value={form.environment}
              onChange={handleChange}
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            >
              {environments.map((env) => (
                <option key={env} value={env}>
                  {env}
                </option>
              ))}
            </FieldSelect>
          </Field>

          {/* Base URL */}
          <Field className="md:col-span-2">
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              {form.gateway_type === 'envoy' ? 'STOA Connect Admin API URL' : 'Admin API URL'}{' '}
              <span className="text-red-500">*</span>
            </FieldLabel>
            <FieldInput
              type="url"
              name="base_url"
              value={form.base_url}
              onChange={handleChange}
              required
              placeholder="https://gateway-admin.example.com"
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
          </Field>

          {form.gateway_type === 'envoy' && (
            <Field className="md:col-span-2">
              <FieldLabel>Envoy target URL (optional)</FieldLabel>
              <FieldInput
                type="url"
                name="target_gateway_url"
                value={form.target_gateway_url}
                onChange={handleChange}
                placeholder="https://envoy.example.com"
                className="w-full rounded-lg border border-neutral-300 px-3 py-2 text-sm dark:border-neutral-600 dark:bg-neutral-700"
              />
            </Field>
          )}

          {/* Tenant (optional) */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Tenant ID
            </FieldLabel>
            <FieldInput
              type="text"
              name="tenant_id"
              value={form.tenant_id}
              onChange={handleChange}
              placeholder="Leave empty for platform-wide"
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
          </Field>

          {/* Capabilities */}
          <Field>
            <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300 mb-1">
              Capabilities
            </FieldLabel>
            <FieldInput
              type="text"
              name="capabilities"
              value={form.capabilities}
              onChange={handleChange}
              placeholder="rest, oidc, rate_limiting"
              className="w-full border border-neutral-300 dark:border-neutral-600 rounded-lg px-3 py-2 text-sm bg-white dark:bg-neutral-700 dark:text-white focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
            />
            <p className="text-xs text-muted mt-1">Comma-separated list</p>
          </Field>
        </div>

        {/* Actions */}
        <div className="flex gap-3 pt-2">
          <button
            type="submit"
            disabled={submitting}
            className="bg-blue-600 text-white px-4 py-2 rounded-lg hover:bg-blue-700 disabled:opacity-50 transition-colors text-sm font-medium"
          >
            {submitting ? 'Registering...' : 'Register Gateway'}
          </button>
          <button
            type="button"
            onClick={onCancel}
            className="border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 px-4 py-2 rounded-lg hover:bg-neutral-50 dark:hover:bg-neutral-700 transition-colors text-sm"
          >
            Cancel
          </button>
        </div>
      </form>
    </div>
  );
}
