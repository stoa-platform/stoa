export const emptyParameter = {
  id: 0,
  name: '',
  location: 'query',
  type: 'string',
  required: false,
  example: '',
};
export const emptyResponse = { id: 0, status: '200', example: '' };
export const emptyRow = {
  id: 0,
  method: 'GET',
  path: '',
  summary: '',
  description: '',
  request: '',
  parameters: [] as (typeof emptyParameter)[],
  responses: [emptyResponse],
};

// Allow URI path characters, complete percent escapes and named path parameters.
const pathPattern = /^\/(?:[A-Za-z0-9._~!$&'()*+,;=:@/-]|%[\da-fA-F]{2}|\{[\w.-]+\})*$/;
const placeholder = /\{([\w.-]+)\}/g;

function parseExample(text: string, label: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    throw new Error(`${label} must be valid JSON.`);
  }
}

function jsonBody(text: string, label: string) {
  if (!text.trim()) return undefined;
  return { content: { 'application/json': { example: parseExample(text, label) } } };
}

function parameterExample({ type, example, name }: typeof emptyParameter) {
  if (example === '') return undefined;
  if (type === 'string') return example;
  const value = parseExample(example, `Example for ${name} (${type})`);
  if (type === 'integer' && Number.isInteger(value)) return value;
  if (type === 'number' && Number.isFinite(value)) return value;
  if (type === 'boolean' && typeof value === 'boolean') return value;
  throw new Error(`Example for ${name} must match type ${type}.`);
}

function buildOperation(row: typeof emptyRow) {
  const { path, summary, description, request } = row;
  const placeholders = new Set(Array.from(path.matchAll(placeholder), (match) => match[1]));
  const seen = new Set<string>();
  const parameters = row.parameters.map((param, index) => {
    const { type, location, required } = param;
    const name = param.name.trim();
    if (!name) throw new Error(`Parameter ${index + 1} needs a name.`);
    const key = location + ':' + (location === 'header' ? name.toLowerCase() : name);
    if (seen.has(key)) throw new Error(`Duplicate parameter ${name} in ${location}.`);
    seen.add(key);
    if (location === 'path' && !placeholders.delete(name)) {
      throw new Error(`Add {${name}} to the path or change the parameter location.`);
    }

    return {
      name,
      in: location,
      schema: { type },
      required: location === 'path' || required,
      example: parameterExample(param),
    };
  });
  if (placeholders.size) {
    throw new Error(
      `Use a literal path or add path parameters for ${[...placeholders].join(', ')}.`
    );
  }

  const responses: Record<string, unknown> = {};
  for (const { status, example } of row.responses) {
    if (!/^[1-5]\d\d$/.test(status)) throw new Error('Enter a status code from 100 to 599.');
    if (responses[status]) throw new Error(`Duplicate response status code ${status}.`);
    responses[status] = {
      description: status === '200' ? 'OK' : `HTTP ${status}`,
      ...jsonBody(example, `Response ${status} example`),
    };
  }
  return {
    summary: summary.trim() || undefined,
    description: description.trim() || undefined,
    parameters: parameters.length ? parameters : undefined,
    requestBody: jsonBody(request, 'Request example'),
    responses,
  };
}

export function buildPaths(rows: (typeof emptyRow)[]) {
  if (!rows.length) return 'Add at least one endpoint.';
  const paths: Record<string, Record<string, unknown>> = {};
  const templates = new Map<string, string>();
  for (const [index, row] of rows.entries()) {
    const { path, method } = row;
    if (!pathPattern.test(path)) {
      return `Endpoint ${index + 1} needs a literal path starting with / or a template like /orders/{id}.`;
    }
    const template = path.replace(placeholder, '{}');
    const existing = templates.get(template);
    if (existing && existing !== path) {
      return `Use the same path parameter names as ${existing}.`;
    }
    templates.set(template, path);
    const operations = (paths[path] ??= {});
    const key = method.toLowerCase();
    if (operations[key]) return `Duplicate endpoint ${method} ${path}.`;
    try {
      operations[key] = buildOperation(row);
    } catch (error) {
      return `Endpoint ${index + 1}: ${(error as Error).message}`;
    }
  }
  return paths;
}
