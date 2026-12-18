import { useRef, useState } from 'react';
import { Button } from '@stoa/shared/components/Button';

interface EditorProps {
  info: { title: string; version: string; description: string };
  hasSpec: boolean;
  onGenerate: (spec: string) => void;
}

const methods = ['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'TRACE'];
const emptyRow = { id: 0, method: 'GET', path: '', summary: '' };
const inputClass =
  'mt-1 block w-full rounded border border-neutral-300 bg-white p-2 text-sm dark:border-neutral-600 dark:bg-neutral-700';

function isLiteralPath(path: string) {
  if (!path.startsWith('/')) return false;

  for (let i = 1; i < path.length; i++) {
    if (path[i] === '%') {
      if (!/^[0-9a-fA-F]{2}$/.test(path.slice(i + 1, i + 3))) return false;
      i += 2;
    } else if (!/[A-Za-z0-9._~!$&'()*+,;=:@/-]/.test(path[i])) {
      return false;
    }
  }
  return true;
}

function buildSpec(info: EditorProps['info'], rows: (typeof emptyRow)[]) {
  if (Object.values(info).some((value) => typeof value !== 'string' || !value.trim())) {
    return 'Fill in Display Name, Version and Description under Basic Information.';
  }
  if (!rows.length) return 'Add at least one endpoint.';

  const paths: Record<string, Record<string, unknown>> = {};
  for (const [index, { method, path, summary }] of rows.entries()) {
    if (!isLiteralPath(path)) {
      return `Endpoint ${index + 1} needs a literal path starting with / without spaces, braces, queries or fragments.`;
    }
    const operations = (paths[path] ??= {});
    const key = method.toLowerCase();
    if (operations[key]) return `Duplicate endpoint ${method} ${path}.`;
    operations[key] = {
      summary: summary.trim() || undefined,
      responses: { '200': { description: 'OK' } },
    };
  }
  return { openapi: '3.0.3', info, paths };
}

export function OpenApiDraftEditor({ info, hasSpec, onGenerate }: EditorProps) {
  const [rows, setRows] = useState([emptyRow]);
  const nextId = useRef(1);
  const [showError, setShowError] = useState(false);
  const spec = buildSpec(info, rows);

  function update(id: number, patch: Partial<typeof emptyRow>) {
    setRows(rows.map((row) => (row.id === id ? { ...row, ...patch } : row)));
  }

  function generate() {
    if (typeof spec === 'string') {
      setShowError(true);
      return;
    }
    if (hasSpec && !window.confirm('Replace the current OpenAPI spec with the generated JSON?')) {
      return;
    }
    onGenerate(JSON.stringify(spec, null, 2));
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
      {rows.map(({ id, method, path, summary }, index) => (
        <div
          key={id}
          className="mb-3 grid items-end gap-2 sm:grid-cols-[7rem_minmax(0,1fr)_minmax(0,1fr)_auto]"
        >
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
              placeholder="/orders"
              onChange={(e) => update(id, { path: e.target.value })}
            />
          </label>
          <label>
            Summary
            <input
              aria-label={`Summary ${index + 1}`}
              className={inputClass}
              value={summary}
              placeholder="List orders"
              onChange={(e) => update(id, { summary: e.target.value })}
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
      ))}
      {showError && typeof spec === 'string' && (
        <p role="alert" className="mb-2 text-red-700 dark:text-red-400">
          {spec}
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
