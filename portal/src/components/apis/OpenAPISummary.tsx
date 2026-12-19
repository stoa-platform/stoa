// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { validatePrefill, verbs } from '../testing/http';
import type { RequestConfig, Header } from '../testing';

interface OpenAPISummaryProps {
  onTryIt?: (request: RequestConfig) => void;
  spec: object | null;
  methodColors?: Record<string, string>;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

type Fields = Record<string, unknown>;

function example(source: Fields) {
  if (source.example !== undefined) return source.example;
  if (isRecord(source.examples)) {
    for (const entry of Object.values(source.examples)) {
      if (isRecord(entry) && entry.value !== undefined) return entry.value;
    }
  }
  const schema = isRecord(source.schema) ? source.schema : {};
  if (schema.example !== undefined) return schema.example;
  return Array.isArray(schema.examples) ? schema.examples[0] : schema.default;
}

function payload(source: unknown) {
  if (!isRecord(source) || !isRecord(source.content)) return;
  for (const [type, media] of Object.entries(source.content)) {
    if (!isRecord(media)) continue;
    const value = example(media);
    if (value === undefined) continue;
    const text =
      typeof value === 'string' && !type.toLowerCase().includes('json')
        ? value
        : JSON.stringify(value, null, 2);
    return { type, text };
  }
}

type Method = RequestConfig['method'];

function getExamples(method: Method, path: string, shared: unknown, operation: Fields) {
  const parameters = new Map<string, Fields>();
  for (const list of [shared, operation.parameters]) {
    if (!Array.isArray(list)) continue;
    for (const param of list) {
      if (isRecord(param) && typeof param.name === 'string' && typeof param.in === 'string') {
        parameters.set(`${param.in}:${param.name}`, param);
      }
    }
  }

  const body = payload(operation.requestBody);
  const headers: Header[] = [];
  const queryParams: Header[] = [];
  for (const param of parameters.values()) {
    const key = String(param.name);
    const sample = example(param);
    if (!key || sample === undefined) continue;
    const value = typeof sample === 'string' ? sample : JSON.stringify(sample);
    if (param.in === 'path') path = path.split(`{${key}}`).join(encodeURIComponent(value));
    if (param.in === 'query') queryParams.push({ key, value, enabled: true });
    if (param.in === 'header') headers.push({ key, value, enabled: true });
  }
  if (body) headers.push({ key: 'Content-Type', value: body.type, enabled: true });

  const request = { method, path, headers, queryParams, body: body?.text ?? '' };
  const query = new URLSearchParams(queryParams.map(({ key, value }) => [key, value]));
  const lines = [`${method} ${path}${query.size ? '?' + query : ''} HTTP/1.1`];
  for (const { key, value } of headers) lines.push(`${key}: ${value}`);
  if (body) lines.push('', body.text);

  const responses = isRecord(operation.responses) ? operation.responses : {};
  const results = Object.entries(responses).flatMap(([status, response]) => {
    if (!isRecord(response) || status.startsWith('x-')) return [];
    const label = `${status} ${readText(response.description)}`.trim();
    return [label, payload(response)?.text].filter(Boolean).join('\n');
  });
  const examples = { Request: lines.join('\n'), Response: results.join('\n\n') };
  return { request: validatePrefill(request), examples };
}

function readText(value: unknown) {
  return typeof value === 'string' ? value.trim() : '';
}

function getOperations(paths: unknown) {
  if (!isRecord(paths)) return [];

  return Object.entries(paths).flatMap(([path, item]) => {
    if (!path.startsWith('/') || !isRecord(item)) return [];

    return verbs.flatMap((method) => {
      const operation = item[method.toLowerCase()];
      if (!isRecord(operation)) return [];

      return {
        method,
        ...getExamples(method, path, item.parameters, operation),
        path,
        label: readText(operation.summary) || readText(operation.operationId),
      };
    });
  });
}

export function OpenAPISummary({ spec, methodColors, onTryIt }: OpenAPISummaryProps) {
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
          {operations.map(({ method, path, label, request, examples }) => (
            <li
              key={`${method} ${path}`}
              className="flex flex-wrap items-center gap-3 px-4 py-4 text-sm"
            >
              <span
                className={`min-w-[4.25rem] rounded px-2 py-1 text-center font-mono text-xs font-semibold ${methodColors?.[method] || 'bg-neutral-100 text-neutral-800 dark:bg-neutral-700 dark:text-neutral-200'}`}
              >
                {method}
              </span>
              <code className="break-all text-neutral-900 dark:text-white">{path}</code>
              {label && <span className="text-neutral-600 dark:text-neutral-300">{label}</span>}
              {onTryIt && request && (
                <button
                  type="button"
                  aria-label={`Try It: ${method} ${path}`}
                  onClick={() => onTryIt(request)}
                  className="ml-auto rounded-md bg-primary-600 px-3 py-1.5 font-medium text-white hover:bg-primary-700"
                >
                  Try It
                </button>
              )}
              <div className="grid w-full gap-3 md:grid-cols-2">
                {Object.entries(examples).map(([heading, content]) => (
                  <div key={heading} className="min-w-0">
                    <h4 className="mb-1 font-medium text-neutral-700 dark:text-neutral-200">
                      {heading}
                    </h4>
                    <pre className="max-h-64 overflow-auto rounded-lg bg-neutral-900 p-3 text-xs leading-5 text-neutral-100">
                      <code>{content || 'No response documented'}</code>
                    </pre>
                  </div>
                ))}
              </div>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-neutral-600 dark:text-neutral-300">No operations found</p>
      )}
    </section>
  );
}
