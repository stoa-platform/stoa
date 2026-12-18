import { useRef, useState } from 'react';
import { Button } from '@stoa/shared/components/Button';
import { buildPaths, emptyRow, emptyParameter, emptyResponse } from './openApiDraft';

interface EditorProps {
  info: { title: string; version: string; description: string };
  hasSpec: boolean;
  onGenerate: (spec: string) => void;
}

const methods = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'TRACE'];
const inputClass =
  'mt-1 block w-full rounded border border-neutral-300 bg-white p-2 text-sm dark:border-neutral-600 dark:bg-neutral-700';

function field(
  label: string,
  value: string,
  change: (value: string) => void,
  options?: string[] | 'json'
) {
  const props = {
    className: inputClass,
    value,
    onChange: (
      event: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>
    ) => change(event.target.value),
  };
  return (
    <label className="block min-w-0">
      {label}
      {options === 'json' ? (
        <textarea {...props} rows={2} spellCheck={false} />
      ) : options ? (
        <select {...props}>
          {options.map((option) => (
            <option key={option}>{option}</option>
          ))}
        </select>
      ) : (
        <input {...props} />
      )}
    </label>
  );
}

function replaceItem<T extends { id: number }>(items: T[], id: number, patch: Partial<T>) {
  return items.map((item) => (item.id === id ? { ...item, ...patch } : item));
}

export function OpenApiDraftEditor({ info, hasSpec, onGenerate }: EditorProps) {
  const [rows, setRows] = useState([emptyRow]);
  const nextId = useRef(1);
  const [showError, setShowError] = useState(false);
  const paths = buildPaths(rows);
  const error = Object.values(info).some((value) => typeof value !== 'string' || !value.trim())
    ? 'Fill in Display Name, Version and Description under Basic Information.'
    : typeof paths === 'string'
      ? paths
      : null;

  function update(id: number, patch: Partial<typeof emptyRow>) {
    setRows(replaceItem(rows, id, patch));
  }

  function generate() {
    if (error) {
      setShowError(true);
      return;
    }
    if (hasSpec && !window.confirm('Replace the current OpenAPI spec with the generated JSON?')) {
      return;
    }
    onGenerate(JSON.stringify({ openapi: '3.0.3', info, paths }, null, 2));
    setShowError(false);
  }

  return (
    <details
      data-testid="api-draft-editor"
      className="rounded-lg bg-neutral-50 p-3 text-sm text-neutral-800 dark:bg-neutral-900 dark:text-neutral-100"
    >
      <summary className="cursor-pointer font-medium">Visual OpenAPI editor</summary>
      <p className="my-2 text-xs">
        Generate OpenAPI 3.0.3 from Basic Information and the endpoints below. Changes apply only
        when you generate the specification.
      </p>
      {rows.map(
        ({ id, method, path, summary, description, parameters, request, responses }, index) => (
          <fieldset
            key={id}
            className="mb-3 min-w-0 space-y-2 rounded-lg border p-3 dark:border-neutral-700"
          >
            <legend className="px-1 font-medium">Endpoint {index + 1}</legend>
            <div className="grid items-end gap-2 sm:grid-cols-[7rem_minmax(0,1fr)_auto]">
              <label>
                Method
                <select
                  aria-label={`Method ${index + 1}`}
                  className={inputClass}
                  value={method}
                  onChange={(e) => update(id, { method: e.target.value })}
                >
                  {methods.map((value) => (
                    <option key={value}>{value}</option>
                  ))}
                </select>
              </label>
              <label>
                Path
                <input
                  aria-label={`Path ${index + 1}`}
                  className={inputClass}
                  value={path}
                  placeholder="/orders or /orders/{id}"
                  onChange={(e) => update(id, { path: e.target.value })}
                />
              </label>
              <Button
                size="sm"
                variant="ghost"
                aria-label={`Remove endpoint ${index + 1}`}
                onClick={() => setRows(rows.filter((row) => row.id !== id))}
              >
                Remove
              </Button>
            </div>
            {field(`Summary ${index + 1}`, summary, (value) => update(id, { summary: value }))}
            {field(`Description ${index + 1}`, description, (value) =>
              update(id, { description: value })
            )}
            <p className="font-medium">Parameters</p>
            {parameters.map((param, i) => {
              const edit = (patch: Partial<typeof param>) =>
                update(id, { parameters: replaceItem(parameters, param.id, patch) });
              return (
                <fieldset key={param.id} className="grid min-w-0 gap-2 sm:grid-cols-3">
                  <legend className="sr-only">Parameter {i + 1}</legend>
                  {field('Name', param.name, (name) => edit({ name }))}
                  {field('Location', param.location, (location) => edit({ location }), [
                    'query',
                    'path',
                    'header',
                  ])}
                  {field('Type', param.type, (type) => edit({ type }), [
                    'string',
                    'integer',
                    'number',
                    'boolean',
                  ])}
                  {field('Example', param.example, (example) => edit({ example }))}
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={param.location === 'path' || param.required}
                      disabled={param.location === 'path'}
                      onChange={(e) => edit({ required: e.target.checked })}
                    />{' '}
                    Required
                  </label>
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      update(id, { parameters: parameters.filter((p) => p.id !== param.id) })
                    }
                  >
                    Remove parameter
                  </Button>
                </fieldset>
              );
            })}
            <Button
              size="sm"
              variant="secondary"
              onClick={() =>
                update(id, {
                  parameters: [...parameters, { ...emptyParameter, id: nextId.current++ }],
                })
              }
            >
              Add parameter
            </Button>
            <details>
              <summary className="cursor-pointer font-medium">Request and responses</summary>
              {field(
                'Request example (JSON)',
                request,
                (value) => update(id, { request: value }),
                'json'
              )}
              {responses.map((response, i) => {
                const edit = (patch: Partial<typeof response>) =>
                  update(id, { responses: replaceItem(responses, response.id, patch) });
                return (
                  <fieldset
                    key={response.id}
                    className="my-2 grid min-w-0 gap-2 sm:grid-cols-[7rem_minmax(0,1fr)]"
                  >
                    <legend className="sr-only">Response {i + 1}</legend>
                    {field('Status code', response.status, (status) => edit({ status }))}
                    {field(
                      'Response example (JSON)',
                      response.example,
                      (example) => edit({ example }),
                      'json'
                    )}
                    {responses.length > 1 && (
                      <Button
                        size="sm"
                        variant="ghost"
                        className="sm:col-span-2"
                        onClick={() =>
                          update(id, { responses: responses.filter((r) => r.id !== response.id) })
                        }
                      >
                        Remove response
                      </Button>
                    )}
                  </fieldset>
                );
              })}
              <Button
                size="sm"
                variant="secondary"
                onClick={() =>
                  update(id, {
                    responses: [
                      ...responses,
                      { ...emptyResponse, status: '', id: nextId.current++ },
                    ],
                  })
                }
              >
                Add response
              </Button>
            </details>
          </fieldset>
        )
      )}
      <details className="mb-3" data-testid="api-draft-preview">
        <summary className="cursor-pointer font-medium">Live preview</summary>
        <ul className="my-2 space-y-2 break-words">
          {rows.map(({ id, method, path, summary, description }) => (
            <li key={id}>
              <strong>{method}</strong> {path} {summary && `— ${summary}`}
              {description && <p>{description}</p>}
            </li>
          ))}
        </ul>
        {typeof paths === 'string' ? (
          <p>{paths}</p>
        ) : (
          <pre
            data-testid="api-draft-paths"
            className="max-h-64 overflow-auto rounded bg-neutral-900 p-3 text-xs text-neutral-100"
          >
            {JSON.stringify(paths, null, 2)}
          </pre>
        )}
      </details>
      {showError && error && (
        <p role="alert" className="mb-2 text-red-700 dark:text-red-400">
          {error}
        </p>
      )}
      <div className="flex flex-wrap justify-between gap-2">
        <Button
          size="sm"
          variant="secondary"
          onClick={() => setRows([...rows, { ...emptyRow, id: nextId.current++ }])}
        >
          Add endpoint
        </Button>
        <Button size="sm" onClick={generate}>
          Generate specification
        </Button>
      </div>
    </details>
  );
}
