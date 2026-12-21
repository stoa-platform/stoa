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

const placeholder = /\{([\w.-]+)\}/g;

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

function parseExample(text: string, label: string, { requireFiniteNumbers = false } = {}): unknown {
  try {
    if (!requireFiniteNumbers) return JSON.parse(text);
    return JSON.parse(text, (_key, value: unknown) => {
      if (typeof value === 'number' && !Number.isFinite(value)) {
        throw new Error(`${label} contains a non-finite number.`);
      }
      return value;
    });
  } catch (error) {
    if (error instanceof SyntaxError) throw new Error(`${label} must be valid JSON.`);
    throw error;
  }
}

function jsonBody(text: string, label: string) {
  if (!text.trim()) return undefined;
  const example = parseExample(text, label, { requireFiniteNumbers: true });
  return { content: { 'application/json': { example } } };
}

function parameterExample({ type, example, name }: typeof emptyParameter) {
  if (example === '') return undefined;
  if (type === 'string') return example;
  const value = parseExample(example, `Example for ${name} (${type})`);
  if (
    (type === 'number' || type === 'integer') &&
    value === 0 &&
    /[1-9]/.test(example.split(/[eE]/)[0])
  ) {
    throw new Error(`Example for ${name} underflows to zero.`);
  }
  if (type === 'integer' && typeof value === 'number') {
    if (Number.isSafeInteger(value)) {
      // JSON.parse can round away fractional digits, so check the original decimal text.
      const [mantissa, exponent = '0'] = example.trim().split(/[eE]/);
      const [whole, fraction = ''] = mantissa.split('.');
      const fractionalDigits = fraction.length - Number(exponent);
      if (fractionalDigits > 0 && /[1-9]/.test((whole + fraction).slice(-fractionalDigits))) {
        throw new Error(`Example for ${name} must be an integer.`);
      }
      return value;
    }
    if (Math.abs(value) > Number.MAX_SAFE_INTEGER) {
      throw new Error(`Example for ${name} is outside the safe integer range.`);
    }
  }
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
    if (location === 'header' && !/^[!#$%&'*+.^_`|~0-9A-Za-z-]+$/.test(name)) {
      throw new Error('Invalid header name.');
    }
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
    // Validate the literal parts while leaving unmatched braces visible to the scanner.
    if (!isLiteralPath(path.replace(placeholder, 'x'))) {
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
