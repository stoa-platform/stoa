// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

interface OpenAPISummaryProps {
  spec: object | null;
  methodColors?: Record<string, string>;
}

const methods = ['get', 'put', 'post', 'delete', 'options', 'head', 'patch', 'trace'];

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function readText(value: unknown) {
  return typeof value === 'string' ? value.trim() : '';
}

function getOperations(paths: unknown) {
  if (!isRecord(paths)) return [];

  return Object.entries(paths).flatMap(([path, item]) => {
    if (!path.startsWith('/') || !isRecord(item)) return [];

    return methods.flatMap((method) => {
      const operation = item[method];
      if (!isRecord(operation)) return [];

      return {
        method: method.toUpperCase(),
        path,
        label: readText(operation.summary) || readText(operation.operationId),
      };
    });
  });
}

export function OpenAPISummary({ spec, methodColors }: OpenAPISummaryProps) {
  const document = isRecord(spec) ? spec : {};
  const info = isRecord(document.info) ? document.info : {};
  const title = readText(info.title);
  const version = readText(info.version);
  const description = readText(info.description);
  const operations = getOperations(document.paths);

  return (
    <section className="mb-6 space-y-3 break-words" data-testid="openapi-summary">
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-lg font-semibold text-neutral-900 dark:text-white">
          {title || 'API overview'}
        </h3>
        {version && (
          <span className="rounded-full bg-neutral-100 px-2 py-1 text-xs font-medium text-neutral-700 dark:bg-neutral-700 dark:text-neutral-200">
            {version}
          </span>
        )}
      </div>
      {description && (
        <p className="whitespace-pre-line text-sm text-neutral-600 dark:text-neutral-300">
          {description}
        </p>
      )}
      {operations.length > 0 ? (
        <ul
          aria-label="Operations"
          className="divide-y divide-neutral-200 rounded-lg border border-neutral-200 dark:divide-neutral-700 dark:border-neutral-700"
        >
          {operations.map(({ method, path, label }) => (
            <li
              key={`${method} ${path}`}
              className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 text-sm"
            >
              <span
                className={`min-w-[4.25rem] rounded px-2 py-1 text-center font-mono text-xs font-semibold ${methodColors?.[method] || 'bg-neutral-100 text-neutral-800 dark:bg-neutral-700 dark:text-neutral-200'}`}
              >
                {method}
              </span>
              <code className="break-all text-neutral-900 dark:text-white">{path}</code>
              {label && <span className="text-neutral-600 dark:text-neutral-300">{label}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">No operations found</p>
      )}
    </section>
  );
}
