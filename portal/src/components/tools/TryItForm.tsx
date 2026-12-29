import {
  Field,
  FieldLabel,
  FieldSelect,
  FieldTextarea,
  FieldInput,
  Form,
  FormError,
} from '@stoa/shared/components/Field';
/**
 * Try It Form Component
 *
 * Dynamic form generator based on JSON Schema that allows testing tools.
 * Features:
 * - Auto-generates form fields from schema
 * - Validates input based on schema constraints
 * - Shows request/response
 * - Supports nested objects and arrays
 */

import { useState, useCallback, useEffect, useRef, type ReactNode } from 'react';
import {
  Play,
  Loader2,
  Copy,
  Check,
  AlertCircle,
  ChevronDown,
  ChevronUp,
  Plus,
  Trash2,
  Info,
} from 'lucide-react';
import Ajv from 'ajv';
import addFormats from 'ajv-formats';
import type { MCPInputSchema, MCPPropertySchema } from '../../types';
import { UnsupportedRuleError, validateWithoutEval } from './validateWithoutEval';

const INVOKE_TIMEOUT_MS = 30_000;
const MAX_RESPONSE_CHARS = 100_000;

interface TryItFormProps {
  schema: MCPInputSchema | null | undefined;
  toolName: string;
  onInvoke?: (args: Record<string, unknown>, signal: AbortSignal) => Promise<unknown>;
  isLoading?: boolean;
  className?: string;
}

// eslint-disable-next-line react-refresh/only-export-components -- validation utility co-located with form
export function validateField(
  value: unknown,
  property: MCPPropertySchema,
  isRequired: boolean
): string | undefined {
  const strVal = typeof value === 'string' ? value : '';
  const isEmpty = value === undefined || value === '' || value === null;

  if (isRequired && isEmpty) {
    return 'This field is required';
  }
  if (isEmpty) return undefined;

  if (property.type === 'string' && typeof value === 'string') {
    const length = Array.from(value).length;
    if (property.minLength !== undefined && length < property.minLength) {
      return `Minimum length is ${property.minLength}`;
    }
    if (property.maxLength !== undefined && length > property.maxLength) {
      return `Maximum length is ${property.maxLength}`;
    }
    if (property.pattern) {
      try {
        if (!new RegExp(property.pattern).test(value)) {
          return `Must match pattern: ${property.pattern}`;
        }
      } catch {
        // Invalid regex in schema — skip validation
      }
    }
    if (property.enum && !property.enum.includes(value)) {
      return `Must be one of: ${property.enum.join(', ')}`;
    }
  }

  if (property.type === 'number' || property.type === 'integer') {
    const numVal = typeof value === 'number' ? value : Number(strVal);
    if (isNaN(numVal)) return 'Must be a valid number';
    if (property.minimum !== undefined && numVal < property.minimum) {
      return `Minimum value is ${property.minimum}`;
    }
    if (property.maximum !== undefined && numVal > property.maximum) {
      return `Maximum value is ${property.maximum}`;
    }
  }

  return undefined;
}

interface FormFieldProps {
  name: string;
  property: MCPPropertySchema;
  value: unknown;
  onChange: (value: unknown) => void;
  isRequired: boolean;
  error?: string;
}

function FormField({ name, property, value, onChange, isRequired, error }: FormFieldProps) {
  const [showDescription, setShowDescription] = useState(false);

  const handleChange = useCallback(
    (newValue: unknown) => {
      onChange(newValue);
    },
    [onChange]
  );

  // String input
  if (property.type === 'string') {
    // Enum - render as select
    if (property.enum) {
      return (
        <Field error={error} className="space-y-1">
          <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
            {name}
            {isRequired && <span className="text-red-500 ml-1">*</span>}
          </FieldLabel>
          <FieldSelect
            value={(value as string) || ''}
            onChange={(e) => handleChange(e.target.value)}
            className={`w-full px-3 py-2 border rounded-lg text-sm dark:bg-neutral-800 dark:text-white focus:outline-none focus:ring-2 focus:ring-primary-500 ${
              error
                ? 'border-red-300 dark:border-red-700'
                : 'border-neutral-300 dark:border-neutral-600'
            }`}
          >
            <option value="">Select {name}...</option>
            {property.enum.map((opt) => (
              <option key={opt} value={opt}>
                {opt}
              </option>
            ))}
          </FieldSelect>
          {property.description && (
            <p className="text-xs text-neutral-500 dark:text-neutral-400">{property.description}</p>
          )}
        </Field>
      );
    }

    // Textarea for long text
    if (property.maxLength && property.maxLength > 200) {
      return (
        <Field error={error} className="space-y-1">
          <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
            {name}
            {isRequired && <span className="text-red-500 ml-1">*</span>}
          </FieldLabel>
          <FieldTextarea
            value={(value as string) || ''}
            onChange={(e) => handleChange(e.target.value)}
            placeholder={property.description || `Enter ${name}...`}
            rows={3}
            className={`w-full px-3 py-2 border rounded-lg text-sm font-mono dark:bg-neutral-800 dark:text-white focus:outline-none focus:ring-2 focus:ring-primary-500 ${
              error
                ? 'border-red-300 dark:border-red-700'
                : 'border-neutral-300 dark:border-neutral-600'
            }`}
          />
          {property.description && (
            <p className="text-xs text-neutral-500 dark:text-neutral-400">{property.description}</p>
          )}
        </Field>
      );
    }

    // Regular text input
    return (
      <Field error={error} className="space-y-1">
        <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
          {name}
          {isRequired && <span className="text-red-500 ml-1">*</span>}
          {property.description && (
            <button
              type="button"
              onClick={() => setShowDescription(!showDescription)}
              className="ml-1 text-muted hover:text-neutral-600 dark:hover:text-neutral-300"
            >
              <Info className="h-3 w-3 inline" />
            </button>
          )}
        </FieldLabel>
        <FieldInput
          type={property.format === 'email' ? 'email' : property.format === 'uri' ? 'url' : 'text'}
          value={(value as string) || ''}
          onChange={(e) => handleChange(e.target.value)}
          placeholder={property.default?.toString() || `Enter ${name}...`}
          className={`w-full px-3 py-2 border rounded-lg text-sm dark:bg-neutral-800 dark:text-white focus:outline-none focus:ring-2 focus:ring-primary-500 ${
            error
              ? 'border-red-300 dark:border-red-700'
              : 'border-neutral-300 dark:border-neutral-600'
          }`}
        />
        {showDescription && property.description && (
          <p className="text-xs text-neutral-500 bg-neutral-50 dark:bg-neutral-800 p-2 rounded">
            {property.description}
          </p>
        )}
      </Field>
    );
  }

  // Number input
  if (property.type === 'number' || property.type === 'integer') {
    return (
      <Field error={error} className="space-y-1">
        <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
          {name}
          {isRequired && <span className="text-red-500 ml-1">*</span>}
        </FieldLabel>
        <FieldInput
          type="number"
          value={value !== undefined ? (value as number) : ''}
          onChange={(e) => handleChange(e.target.value ? Number(e.target.value) : undefined)}
          placeholder={property.default?.toString() || `Enter ${name}...`}
          min={property.minimum}
          max={property.maximum}
          step={property.type === 'integer' ? 1 : 'any'}
          className={`w-full px-3 py-2 border rounded-lg text-sm dark:bg-neutral-800 dark:text-white focus:outline-none focus:ring-2 focus:ring-primary-500 ${
            error
              ? 'border-red-300 dark:border-red-700'
              : 'border-neutral-300 dark:border-neutral-600'
          }`}
        />
        {property.description && (
          <p className="text-xs text-neutral-500 dark:text-neutral-400">{property.description}</p>
        )}
        {(property.minimum !== undefined || property.maximum !== undefined) && (
          <p className="text-xs text-muted">
            {property.minimum !== undefined && `Min: ${property.minimum}`}
            {property.minimum !== undefined && property.maximum !== undefined && ' • '}
            {property.maximum !== undefined && `Max: ${property.maximum}`}
          </p>
        )}
      </Field>
    );
  }

  // Boolean input
  if (property.type === 'boolean') {
    return (
      <Field error={error} className="space-y-1">
        <label className="flex items-center gap-2 cursor-pointer">
          <FieldInput
            type="checkbox"
            checked={!!value}
            onChange={(e) => handleChange(e.target.checked)}
            className="w-4 h-4 text-primary-600 border-neutral-300 dark:border-neutral-600 rounded focus:ring-primary-500"
          />
          <span className="text-sm font-medium text-neutral-700 dark:text-neutral-300">
            {name}
            {isRequired && <span className="text-red-500 ml-1">*</span>}
          </span>
        </label>
        {property.description && (
          <p className="text-xs text-neutral-500 ml-6">{property.description}</p>
        )}
      </Field>
    );
  }

  // Array input (simple string array)
  if (property.type === 'array') {
    const arrayValue = (value as string[]) || [];

    return (
      <fieldset className="space-y-2">
        <legend className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
          {name}
          {isRequired && <span className="text-red-500 ml-1">*</span>}
        </legend>
        <div className="space-y-2">
          {arrayValue.map((item, idx) => (
            <Field error={error} key={idx} className="flex items-center gap-2">
              <FieldLabel className="sr-only">
                {name} {idx + 1}
              </FieldLabel>
              <FieldInput
                type="text"
                value={item}
                onChange={(e) => {
                  const newArray = [...arrayValue];
                  newArray[idx] = e.target.value;
                  handleChange(newArray);
                }}
                className="flex-1 px-3 py-2 border border-neutral-300 dark:border-neutral-600 dark:bg-neutral-800 dark:text-white rounded-lg text-sm focus:outline-none focus:ring-2 focus:ring-primary-500"
              />
              <button
                aria-label={`Remove ${name} ${idx + 1}`}
                type="button"
                onClick={() => {
                  const newArray = arrayValue.filter((_, i) => i !== idx);
                  handleChange(newArray);
                }}
                className="p-2 text-muted hover:text-red-600 dark:hover:text-red-400 transition-colors"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            </Field>
          ))}
          <button
            type="button"
            onClick={() => handleChange([...arrayValue, ''])}
            className="inline-flex items-center gap-1 px-3 py-1.5 text-sm text-primary-600 hover:text-primary-700 hover:bg-primary-50 rounded-lg transition-colors"
          >
            <Plus className="h-4 w-4" />
            Add item
          </button>
        </div>
        {property.description && (
          <p className="text-xs text-neutral-500 dark:text-neutral-400">{property.description}</p>
        )}
        {error && arrayValue.length === 0 && (
          <p role="alert" className="text-sm text-error-700 dark:text-error-300">
            {error}
          </p>
        )}
      </fieldset>
    );
  }

  // Object - render as JSON textarea
  if (property.type === 'object') {
    const jsonValue = typeof value === 'string' ? value : '';
    let jsonError: string | undefined;
    try {
      if (jsonValue) JSON.parse(jsonValue);
    } catch {
      jsonError = 'Invalid JSON';
    }

    return (
      <Field error={jsonError || error} className="space-y-1">
        <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
          {name}
          {isRequired && <span className="text-red-500 ml-1">*</span>}
          <span className="text-xs text-muted ml-2">(JSON)</span>
        </FieldLabel>
        <FieldTextarea
          value={jsonValue}
          onChange={(e) => handleChange(e.target.value)}
          placeholder={`{\n  "key": "value"\n}`}
          rows={4}
          className={`w-full px-3 py-2 border rounded-lg text-sm font-mono dark:bg-neutral-800 dark:text-white focus:outline-none focus:ring-2 focus:ring-primary-500 ${
            jsonError || error
              ? 'border-red-300 dark:border-red-700'
              : 'border-neutral-300 dark:border-neutral-600'
          }`}
        />
        {property.description && (
          <p className="text-xs text-neutral-500 dark:text-neutral-400">{property.description}</p>
        )}
      </Field>
    );
  }

  // Default fallback - text input
  return (
    <Field error={error} className="space-y-1">
      <FieldLabel className="block text-sm font-medium text-neutral-700 dark:text-neutral-300">
        {name}
        {isRequired && <span className="text-red-500 ml-1">*</span>}
      </FieldLabel>
      <FieldInput
        type="text"
        value={(value as string) || ''}
        onChange={(e) => handleChange(e.target.value)}
        placeholder={`Enter ${name}...`}
        className={`w-full px-3 py-2 border rounded-lg text-sm dark:bg-neutral-800 dark:text-white focus:outline-none focus:ring-2 focus:ring-primary-500 ${
          error
            ? 'border-red-300 dark:border-red-700'
            : 'border-neutral-300 dark:border-neutral-600'
        }`}
      />
    </Field>
  );
}

// One instance per tool: changing tool stops the running invocation and drops its form and response
export function TryItForm(props: TryItFormProps) {
  return <ToolForm key={props.toolName} {...props} />;
}

function ToolForm({
  schema,
  toolName,
  onInvoke,
  isLoading: isLoadingProp = false,
  className = '',
}: TryItFormProps) {
  const [formData, setFormData] = useState<Record<string, unknown>>({});
  const [fieldErrors, setFieldErrors] = useState<Record<string, string | undefined>>({});
  const [response, setResponse] = useState<unknown>(null);
  const [error, setError] = useState<string | null>(null);
  const [showResponse, setShowResponse] = useState(true);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  const [invoking, setInvoking] = useState(false);
  const copyAttempt = useRef(0);
  const stopInvocation = useRef<((reason: string) => void) | null>(null);
  const isLoading = isLoadingProp || invoking;

  useEffect(() => () => stopInvocation.current?.('Stopped waiting.'), []);

  // Settles on result, cancel or timeout, even if the tool ignores the abort signal
  const invoke = async (args: Record<string, unknown>) => {
    if (!onInvoke) return;
    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout> | undefined;
    setInvoking(true);
    try {
      const stopped = new Promise<never>((_, reject) => {
        stopInvocation.current = (reason) => {
          // First: names the outcome. The gateway may go on with a call it already received
          reject(new Error(`${reason} The tool may still have run.`));
          controller.abort();
        };
        timer = setTimeout(
          () => stopInvocation.current?.(`No response after ${INVOKE_TIMEOUT_MS / 1000} seconds.`),
          INVOKE_TIMEOUT_MS
        );
      });
      setResponse(await Promise.race([onInvoke(args, controller.signal), stopped]));
    } catch (err) {
      setError((err as Error).message || 'Failed to invoke tool');
    } finally {
      clearTimeout(timer);
      stopInvocation.current = null;
      setInvoking(false);
    }
  };

  const properties: Record<string, MCPPropertySchema> = schema?.properties || {};
  const requiredFields = schema?.required || [];

  // Render form fields
  const renderFormFields = (): ReactNode => {
    return Object.entries(properties).map(([name, property]) => (
      <FormField
        key={name}
        name={name}
        property={property}
        value={formData[name]}
        onChange={(value) => handleFieldChange(name, value)}
        isRequired={requiredFields.includes(name)}
        error={fieldErrors[name]}
      />
    ));
  };

  const handleFieldChange = useCallback((fieldName: string, value: unknown) => {
    setFormData((prev) => ({
      ...prev,
      [fieldName]: value,
    }));
    setFieldErrors((prev) => {
      if (!prev[fieldName]) return prev;
      const next = { ...prev };
      delete next[fieldName];
      return next;
    });
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setResponse(null);
    resetCopy();

    // Filter out empty values
    let cleanedData = Object.fromEntries(
      Object.entries(formData).filter(([, v]) => v !== undefined && v !== '')
    );

    for (const [name, value] of Object.entries(cleanedData)) {
      if (properties[name]?.type !== 'object' || typeof value !== 'string') continue;
      try {
        cleanedData[name] = JSON.parse(value);
      } catch {
        setFieldErrors({ [name]: 'Invalid JSON' });
        return;
      }
    }

    // Validate against JSON Schema using ajv
    if (schema) {
      // One instance per validation: a schema $id can only be registered once
      const ajv = new Ajv({ allErrors: true, coerceTypes: true });
      addFormats(ajv);
      let valid = false;
      try {
        valid = Boolean(ajv.validate(schema, cleanedData));
      } catch (err) {
        if (!(err instanceof EvalError)) {
          setError('This tool cannot be tested: its input schema is invalid.');
          return;
        }
        // The page CSP forbids the code ajv generates
        try {
          const result = validateWithoutEval(schema, cleanedData, ajv.formats);
          if (!result.valid) {
            setFieldErrors(result.fieldErrors);
            setError('Validation failed — check highlighted fields above');
            return;
          }
          cleanedData = result.data;
        } catch (schemaError) {
          setError(
            schemaError instanceof UnsupportedRuleError
              ? `This tool cannot be tested here: its input schema uses the unsupported rule "${schemaError.message}".`
              : 'This tool cannot be tested: its input schema is invalid.'
          );
          return;
        }
        valid = true;
      }
      if (!valid && ajv.errors) {
        const errors: Record<string, string | undefined> = {};
        for (const err of ajv.errors) {
          const field =
            err.keyword === 'required'
              ? (err.params as { missingProperty: string }).missingProperty
              : err.instancePath.replace(/^\//, '');
          if (field && !errors[field]) {
            errors[field] = err.message ?? 'Invalid value';
          }
        }
        setFieldErrors(errors);
        setError('Validation failed — check highlighted fields above');
        return;
      }
    }
    setFieldErrors({});

    await invoke(cleanedData);
  };

  // Also makes any copy still in progress stale, so it cannot report on a later response
  const resetCopy = () => {
    copyAttempt.current += 1;
    setCopied(false);
    setCopyFailed(false);
  };

  const handleCopyResponse = async () => {
    if (response === null || response === undefined) return;
    resetCopy();
    const attempt = copyAttempt.current;
    const isCurrent = () => attempt === copyAttempt.current;
    try {
      await navigator.clipboard.writeText(JSON.stringify(response, null, 2));
      if (!isCurrent()) return;
      setCopied(true);
      setTimeout(() => isCurrent() && setCopied(false), 2000);
    } catch {
      console.error('Failed to copy');
      if (isCurrent()) setCopyFailed(true);
    }
  };

  const handleReset = () => {
    setFormData({});
    setFieldErrors({});
    setResponse(null);
    setError(null);
    resetCopy();
  };

  const responseText = JSON.stringify(response, null, 2) ?? '';
  const truncated = responseText.length > MAX_RESPONSE_CHARS;

  if (!schema || Object.keys(properties).length === 0) {
    return (
      <div
        className={`bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-lg p-6 ${className}`}
      >
        <h2 className="text-lg font-semibold text-neutral-900 dark:text-white mb-4">Try It</h2>
        <div className="text-center py-8">
          <AlertCircle className="h-12 w-12 text-neutral-300 dark:text-neutral-600 mx-auto mb-3" />
          <p className="text-neutral-500 dark:text-neutral-400 text-sm">
            No input schema available
          </p>
          <p className="text-muted text-xs mt-1">This tool doesn't define input parameters</p>
        </div>
      </div>
    );
  }

  return (
    <div
      role="region"
      aria-label={`Try ${toolName}`}
      className={`bg-white dark:bg-neutral-800 border border-neutral-200 dark:border-neutral-700 rounded-lg overflow-hidden ${className}`}
    >
      {/* Header */}
      <div className="px-6 py-4 bg-neutral-50 dark:bg-neutral-900 border-b border-neutral-200 dark:border-neutral-700">
        <h2 className="text-lg font-semibold text-neutral-900 dark:text-white">Try It</h2>
        <p className="text-sm text-neutral-500 dark:text-neutral-400 mt-1">
          Test this tool with your own parameters
        </p>
      </div>

      <Form error={error} onSubmit={handleSubmit} className="p-6 space-y-4">
        {renderFormFields()}

        {/* Error Display */}
        {error && (
          <FormError className="flex items-start gap-2 p-3 bg-red-50 dark:bg-red-900/20 border border-red-200 dark:border-red-800 rounded-lg">
            <AlertCircle className="h-5 w-5 text-red-500 dark:text-red-400 flex-shrink-0 mt-0.5" />
            <p className="text-sm text-red-700 dark:text-red-400">{error}</p>
          </FormError>
        )}

        {/* Actions */}
        <div className="flex items-center gap-3 pt-2">
          <button
            type="submit"
            disabled={isLoading || !onInvoke}
            className="inline-flex items-center gap-2 px-4 py-2 bg-primary-600 text-white rounded-lg hover:bg-primary-700 disabled:opacity-50 disabled:cursor-not-allowed transition-colors font-medium"
          >
            {isLoading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Invoking...
              </>
            ) : (
              <>
                <Play className="h-4 w-4" />
                Invoke Tool
              </>
            )}
          </button>
          {invoking && (
            <button
              type="button"
              onClick={() => stopInvocation.current?.('You stopped waiting for the response.')}
              className="px-4 py-2 border border-neutral-300 dark:border-neutral-600 text-neutral-700 dark:text-neutral-300 rounded-lg font-medium"
            >
              Cancel
            </button>
          )}
          <button
            type="button"
            disabled={invoking}
            onClick={handleReset}
            className="px-4 py-2 text-neutral-600 dark:text-neutral-400 hover:text-neutral-900 dark:hover:text-white hover:bg-neutral-100 dark:hover:bg-neutral-700 rounded-lg transition-colors font-medium"
          >
            Reset
          </button>
          {!onInvoke && (
            <p className="text-sm text-neutral-600 dark:text-neutral-400">
              Invocation is not available here.
            </p>
          )}
        </div>
      </Form>

      {/* Response Section */}
      {response !== null && (
        <div className="border-t border-neutral-200 dark:border-neutral-700">
          <button
            type="button"
            aria-expanded={showResponse}
            onClick={() => setShowResponse(!showResponse)}
            className="w-full px-6 py-3 flex items-center justify-between bg-neutral-50 dark:bg-neutral-900 hover:bg-neutral-100 dark:hover:bg-neutral-800 transition-colors"
          >
            <span className="text-sm font-medium text-neutral-700 dark:text-neutral-300">
              Response
            </span>
            {showResponse ? (
              <ChevronUp className="h-4 w-4 text-neutral-500 dark:text-neutral-400" />
            ) : (
              <ChevronDown className="h-4 w-4 text-neutral-500 dark:text-neutral-400" />
            )}
          </button>
          {showResponse && (
            <div className="relative">
              {(truncated || copyFailed) && (
                <div role="status" className="px-4 py-2 text-sm text-amber-700 dark:text-amber-400">
                  {truncated && (
                    <p>
                      Only the first 100,000 characters are shown.
                      {!copyFailed && ' Copy gives the full response.'}
                    </p>
                  )}
                  {copyFailed && (
                    <p>
                      {truncated
                        ? 'Could not copy the response. Only the part shown can be copied manually.'
                        : 'Could not copy the response. Select the text and copy it manually.'}
                    </p>
                  )}
                </div>
              )}
              <pre className="p-4 bg-neutral-900 text-neutral-100 text-sm font-mono overflow-x-auto max-h-96">
                {truncated ? responseText.slice(0, MAX_RESPONSE_CHARS) : responseText}
              </pre>
              <button
                type="button"
                onClick={handleCopyResponse}
                aria-label={copied ? 'Copied response' : 'Copy response'}
                className="absolute top-2 right-2 p-2 text-neutral-400 hover:text-white bg-neutral-800 rounded-lg transition-colors"
              >
                {copied ? (
                  <Check className="h-4 w-4 text-green-400" />
                ) : (
                  <Copy className="h-4 w-4" />
                )}
              </button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default TryItForm;
