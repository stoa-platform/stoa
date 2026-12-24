// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import type Ajv from 'ajv';

/**
 * JSON Schema validation for pages whose CSP forbids `unsafe-eval`, where ajv cannot compile.
 * Fails closed: a schema that is invalid, or has a rule not enforced here, throws.
 */

type Json = Record<string, unknown>;
type Formats = Ajv['formats'];
type Failure = { path: string[]; message: string };
type Result = { value: unknown; errors: Failure[] };

export class UnsupportedRuleError extends Error {}

const TYPES: Record<string, (value: unknown) => boolean> = {
  object: isObject,
  array: Array.isArray,
  string: (v) => typeof v === 'string',
  number: isNumber,
  integer: Number.isInteger,
  boolean: (v) => typeof v === 'boolean',
  null: (v) => v === null,
};

function isObject(value: unknown): value is Json {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}
function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}
const isCount = (v: unknown) => Number.isInteger(v) && (v as number) >= 0;
const isBoolean = (v: unknown) => typeof v === 'boolean';
const isFilledArray = (v: unknown) => Array.isArray(v) && v.length > 0;
const isUnique = (v: unknown[]) => new Set(v).size === v.length;
const has = (object: object, key: string) => Object.prototype.hasOwnProperty.call(object, key);
const anything = () => true;

// Every keyword accepted in a schema, with the shape its value must have
const KEYWORDS: Record<string, (value: unknown, formats: Formats) => boolean> = {
  type: (v) => {
    const types = [v].flat();
    return isFilledArray(types) && isUnique(types) && types.every((t) => has(TYPES, String(t)));
  },
  nullable: isBoolean,
  enum: isFilledArray,
  const: anything,
  minimum: isNumber,
  maximum: isNumber,
  exclusiveMinimum: isNumber,
  exclusiveMaximum: isNumber,
  multipleOf: (v) => isNumber(v) && v > 0,
  minLength: isCount,
  maxLength: isCount,
  pattern: (v) => typeof v === 'string' && Boolean(new RegExp(v, 'u')), // throws if invalid
  format: (v, formats) => typeof v === 'string' && has(formats, v),
  items: isSchema,
  minItems: isCount,
  maxItems: isCount,
  uniqueItems: isBoolean,
  properties: (v, formats) => isObject(v) && Object.values(v).every((s) => isSchema(s, formats)),
  required: (v) => Array.isArray(v) && isUnique(v) && v.every((name) => typeof name === 'string'),
  additionalProperties: isSchema,
  minProperties: isCount,
  maxProperties: isCount,
  allOf: isSchemaList,
  anyOf: isSchemaList,
  oneOf: isSchemaList,
  not: isSchema,
  // Annotations: no effect on validity
  $schema: anything,
  $id: anything,
  $comment: anything,
  title: anything,
  description: anything,
  default: anything,
  examples: anything,
  deprecated: anything,
  readOnly: anything,
  writeOnly: anything,
};

function isSchema(schema: unknown, formats: Formats): boolean {
  if (isBoolean(schema)) return true;
  if (!isObject(schema)) return false;
  return Object.entries(schema).every(([keyword, value]) => {
    if (!has(KEYWORDS, keyword)) throw new UnsupportedRuleError(keyword);
    return KEYWORDS[keyword](value, formats);
  });
}
function isSchemaList(value: unknown, formats: Formats): boolean {
  return Array.isArray(value) && value.length > 0 && value.every((s) => isSchema(s, formats));
}

// 0.3 / 0.1 is 2.9999999999999996: allow for the rounding of decimals
function isMultiple(value: number, step: number): boolean {
  const ratio = value / step;
  const gap = Math.abs(ratio - Math.round(ratio));
  return gap <= Number.EPSILON * Math.abs(ratio) * 2;
}

function isEqual(a: unknown, b: unknown): boolean {
  if (Array.isArray(a) && Array.isArray(b)) {
    return a.length === b.length && a.every((item, i) => isEqual(item, b[i]));
  }
  if (isObject(a) && isObject(b)) {
    const keys = Object.keys(a);
    return (
      keys.length === Object.keys(b).length &&
      keys.every((key) => has(b, key) && isEqual(a[key], b[key]))
    );
  }
  return a === b;
}

// Form inputs give text: read it as the declared type when it is an exact match
function coerce(value: unknown, types: string[]): unknown {
  if (typeof value !== 'string') return value;
  if (types.includes('boolean') && (value === 'true' || value === 'false')) return value === 'true';
  const number = value.trim() === '' ? NaN : Number(value);
  return types.some((t) => (t === 'number' || t === 'integer') && TYPES[t](number))
    ? number
    : value;
}

function matchesFormat(value: unknown, format: Formats[string]): boolean {
  if (format === undefined) return false;
  if (typeof format === 'boolean') return format;
  if (format instanceof RegExp) return typeof value !== 'string' || format.test(value);
  if (typeof format === 'function') return typeof value !== 'string' || format(value) === true;
  if (typeof value !== (format.type ?? 'string')) return true;
  const { validate } = format;
  if (typeof validate === 'function') return validate(value as never) === true;
  return new RegExp(validate).test(String(value));
}

function check(schema: unknown, input: unknown, formats: Formats, coercing: boolean): Result {
  if (!isObject(schema)) {
    return { value: input, errors: schema ? [] : [{ path: [], message: 'Unknown property' }] };
  }
  const errors: Failure[] = [];
  const fail = (invalid: boolean, message: string, path: string[] = []) => {
    if (invalid) errors.push({ path, message });
  };
  const rule = <T>(keyword: string) => schema[keyword] as T | undefined;
  const over = (size: number, limit: number | undefined) => limit !== undefined && size > limit;
  const under = (size: number, limit: number | undefined) => limit !== undefined && size < limit;
  const nested = (sub: unknown, item: unknown, key: string) => {
    const result = check(sub, item, formats, coercing);
    result.errors.forEach(({ path, message }) => fail(true, message, [key, ...path]));
    return result.value;
  };

  let value = input;
  if (schema.type !== undefined) {
    const types = [schema.type as string | string[]].flat();
    if (schema.nullable) types.push('null');
    const matches = () => types.some((type) => TYPES[type](value));
    if (coercing && !matches()) value = coerce(value, types);
    if (!matches()) {
      return { value, errors: [{ path: [], message: `Must be of type ${types.join(' or ')}` }] };
    }
  }

  const options = rule<unknown[]>('enum');
  fail(
    options !== undefined && !options.some((option) => isEqual(option, value)),
    `Must be one of: ${options?.map((o) => (typeof o === 'string' ? o : JSON.stringify(o))).join(', ')}`
  );
  fail(
    has(schema, 'const') && !isEqual(schema.const, value),
    `Must be equal to ${JSON.stringify(schema.const)}`
  );
  const format = rule<string>('format');
  fail(
    format !== undefined && !matchesFormat(value, formats[format]),
    `Must match format: ${format}`
  );

  if (typeof value === 'string') {
    const length = Array.from(value).length;
    const pattern = rule<string>('pattern');
    fail(under(length, rule('minLength')), `Minimum length is ${schema.minLength}`);
    fail(over(length, rule('maxLength')), `Maximum length is ${schema.maxLength}`);
    fail(
      pattern !== undefined && !new RegExp(pattern, 'u').test(value),
      `Must match pattern: ${pattern}`
    );
  } else if (typeof value === 'number') {
    const step = rule<number>('multipleOf');
    const { exclusiveMinimum: low, exclusiveMaximum: high } = schema;
    fail(under(value, rule('minimum')), `Minimum value is ${schema.minimum}`);
    fail(over(value, rule('maximum')), `Maximum value is ${schema.maximum}`);
    fail(low !== undefined && value <= (low as number), `Must be greater than ${low}`);
    fail(high !== undefined && value >= (high as number), `Must be less than ${high}`);
    fail(step !== undefined && !isMultiple(value, step), `Must be a multiple of ${step}`);
  } else if (Array.isArray(value)) {
    let items: unknown[] = value;
    if (schema.items !== undefined) {
      items = items.map((item, i) => nested(schema.items, item, String(i)));
    }
    fail(under(items.length, rule('minItems')), `Minimum number of items is ${schema.minItems}`);
    fail(over(items.length, rule('maxItems')), `Maximum number of items is ${schema.maxItems}`);
    fail(
      schema.uniqueItems === true &&
        items.some((item, i) => items.slice(0, i).some((other) => isEqual(item, other))),
      'Items must be unique'
    );
    value = items;
  } else if (isObject(value)) {
    const object = value;
    const properties = rule<Json>('properties') ?? {};
    const size = Object.keys(object).length;
    for (const name of rule<string[]>('required') ?? []) {
      fail(!has(object, name), 'This field is required', [name]);
    }
    fail(under(size, rule('minProperties')), `Minimum properties: ${schema.minProperties}`);
    fail(over(size, rule('maxProperties')), `Maximum properties: ${schema.maxProperties}`);
    value = Object.fromEntries(
      Object.entries(object).map(([key, item]) => {
        const sub = has(properties, key) ? properties[key] : (schema.additionalProperties ?? true);
        return [key, nested(sub, item, key)];
      })
    );
  }

  for (const sub of rule<unknown[]>('allOf') ?? []) {
    const result = check(sub, value, formats, coercing);
    errors.push(...result.errors);
    value = result.value;
  }
  for (const keyword of ['anyOf', 'oneOf']) {
    const branches = rule<unknown[]>(keyword);
    if (!branches) continue;
    // The value as entered wins over its conversion: "5" stays text if text is allowed
    const passing = (convert: boolean) =>
      branches.map((sub) => check(sub, value, formats, convert)).filter((r) => !r.errors.length);
    let passed = passing(false);
    if (coercing && passed.length === 0) passed = passing(true);
    const valid = keyword === 'anyOf' ? passed.length > 0 : passed.length === 1;
    fail(!valid, `Must match ${keyword === 'anyOf' ? 'one' : 'exactly one'} of the allowed forms`);
    if (valid) value = passed[0].value;
  }
  fail(
    schema.not !== undefined && check(schema.not, value, formats, false).errors.length === 0,
    'Must not match the excluded form'
  );

  return { value, errors };
}

/** Returns the data with form text converted to the declared types, and one message per field. */
export function validateWithoutEval(schema: unknown, data: Json, formats: Formats) {
  if (!isSchema(schema, formats)) throw new Error('Invalid schema');
  // Convert first, then judge only the values that are sent: a rule may be read before the
  // one that gives the type, and the order of the rules must not matter
  const converted = check(schema, data, formats, true).value;
  const result = check(schema, converted, formats, false);
  const fieldErrors: Record<string, string> = {};
  for (const { path, message } of result.errors) {
    const [field = '', ...rest] = path;
    fieldErrors[field] ??= rest.length > 0 ? `${rest.join('.')}: ${message}` : message;
  }
  return { data: result.value as Json, valid: result.errors.length === 0, fieldErrors };
}
