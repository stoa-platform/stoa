// @vitest-environment node
import { readdirSync, readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

interface AddHeaderDirective {
  name: string;
  value: string;
  always: boolean;
}

interface LocationBlock {
  pattern: string;
  body: string;
  addHeaders: AddHeaderDirective[];
}

interface ParsedNginxConfig {
  serverDirectives: string;
  serverAddHeaders: AddHeaderDirective[];
  locations: LocationBlock[];
}

/**
 * Remove `# ...` comments outside quoted strings while preserving line structure.
 */
function stripNginxComments(source: string): string {
  let result = '';
  let quote: '"' | "'" | null = null;
  let inComment = false;

  for (let i = 0; i < source.length; i += 1) {
    const ch = source[i];

    if (inComment) {
      if (ch === '\n') {
        inComment = false;
        result += ch;
      }
      continue;
    }

    if (quote !== null) {
      result += ch;
      if (ch === '\\' && i + 1 < source.length) {
        i += 1;
        result += source[i];
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      result += ch;
    } else if (ch === '#') {
      inComment = true;
    } else {
      result += ch;
    }
  }

  return result;
}

/**
 * Find the matching closing `}` for an opening `{` at `openBraceIndex`,
 * ignoring braces inside quoted strings.
 */
function findMatchingBrace(source: string, openBraceIndex: number): number {
  let depth = 0;
  let quote: '"' | "'" | null = null;

  for (let i = openBraceIndex; i < source.length; i += 1) {
    const ch = source[i];

    if (quote !== null) {
      if (ch === '\\' && i + 1 < source.length) {
        i += 1;
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
    } else if (ch === '{') {
      depth += 1;
    } else if (ch === '}') {
      depth -= 1;
      if (depth === 0) {
        return i;
      }
    }
  }

  throw new Error(`Unclosed brace starting at index ${openBraceIndex}`);
}

/**
 * Tokenize a single nginx directive body (everything before `;`),
 * keeping quoted strings as single tokens with outer quotes stripped.
 */
function tokenizeDirective(statement: string): string[] {
  const tokens: string[] = [];
  let current = '';
  let quote: '"' | "'" | null = null;
  let hasToken = false;

  for (let i = 0; i < statement.length; i += 1) {
    const ch = statement[i];

    if (quote !== null) {
      if (ch === '\\' && i + 1 < statement.length) {
        i += 1;
        current += statement[i];
      } else if (ch === quote) {
        quote = null;
      } else {
        current += ch;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      hasToken = true;
    } else if (/\s/.test(ch)) {
      if (hasToken) {
        tokens.push(current);
        current = '';
        hasToken = false;
      }
    } else {
      current += ch;
      hasToken = true;
    }
  }

  if (hasToken) {
    tokens.push(current);
  }

  return tokens;
}

/**
 * Split a flat block (without nested `{ ... }` blocks) into semicolon-terminated
 * statements, ignoring semicolons inside quoted strings.
 */
function splitStatements(blockBody: string): string[] {
  const statements: string[] = [];
  let current = '';
  let quote: '"' | "'" | null = null;

  for (let i = 0; i < blockBody.length; i += 1) {
    const ch = blockBody[i];

    if (quote !== null) {
      current += ch;
      if (ch === '\\' && i + 1 < blockBody.length) {
        i += 1;
        current += blockBody[i];
      } else if (ch === quote) {
        quote = null;
      }
      continue;
    }

    if (ch === '"' || ch === "'") {
      quote = ch;
      current += ch;
    } else if (ch === ';') {
      const trimmed = current.trim();
      if (trimmed.length > 0) {
        statements.push(trimmed);
      }
      current = '';
    } else {
      current += ch;
    }
  }

  return statements;
}

function extractAddHeaders(flatBody: string): AddHeaderDirective[] {
  const headers: AddHeaderDirective[] = [];

  for (const statement of splitStatements(flatBody)) {
    const tokens = tokenizeDirective(statement);
    if (tokens[0] !== 'add_header' || tokens.length < 3) {
      continue;
    }
    const always = tokens.length >= 4 && tokens[tokens.length - 1] === 'always';
    headers.push({
      name: tokens[1],
      value: tokens[2],
      always,
    });
  }

  return headers;
}

function parseNginxConfig(rawConfig: string): ParsedNginxConfig {
  const stripped = stripNginxComments(rawConfig);
  const serverMatch = /\bserver\s*\{/.exec(stripped);
  if (!serverMatch) {
    throw new Error('No server { ... } block found in nginx config');
  }

  const serverOpenBrace = serverMatch.index + serverMatch[0].length - 1;
  const serverCloseBrace = findMatchingBrace(stripped, serverOpenBrace);
  const serverBody = stripped.slice(serverOpenBrace + 1, serverCloseBrace);

  const locations: LocationBlock[] = [];
  let serverDirectives = '';
  let cursor = 0;

  while (cursor < serverBody.length) {
    const remaining = serverBody.slice(cursor);
    const locationMatch = /\blocation\s+([^{]+?)\s*\{/.exec(remaining);
    if (!locationMatch) {
      serverDirectives += remaining;
      break;
    }

    serverDirectives += remaining.slice(0, locationMatch.index);

    const openBrace = cursor + locationMatch.index + locationMatch[0].length - 1;
    const closeBrace = findMatchingBrace(serverBody, openBrace);
    const pattern = locationMatch[1].replace(/\s+/g, ' ').trim();
    const body = serverBody.slice(openBrace + 1, closeBrace);

    locations.push({
      pattern,
      body,
      addHeaders: extractAddHeaders(body),
    });

    cursor = closeBrace + 1;
  }

  return {
    serverDirectives,
    serverAddHeaders: extractAddHeaders(serverDirectives),
    locations,
  };
}

function findHeader(
  headers: AddHeaderDirective[],
  headerName: string
): AddHeaderDirective | undefined {
  const expected = headerName.toLowerCase();
  return headers.find((header) => header.name.toLowerCase() === expected);
}

function parseCspDirectives(cspValue: string): Map<string, string[]> {
  const directives = new Map<string, string[]>();
  for (const part of cspValue.split(';')) {
    const trimmed = part.trim();
    if (!trimmed) {
      continue;
    }
    const [directive, ...sources] = trimmed.split(/\s+/);
    directives.set(directive.toLowerCase(), sources);
  }
  return directives;
}

function assertStrictCsp(header: AddHeaderDirective | undefined, context: string): void {
  expect(header, `${context}: Content-Security-Policy header must be defined`).toBeDefined();
  expect(header?.always, `${context}: Content-Security-Policy must use "always"`).toBe(true);

  const cspValue = header?.value ?? '';
  expect(cspValue.toLowerCase(), `${context}: CSP must not allow unsafe-eval`).not.toContain(
    'unsafe-eval'
  );

  const directives = parseCspDirectives(cspValue);
  expect(directives.get('default-src'), `${context}: CSP must include default-src 'self'`).toEqual([
    "'self'",
  ]);
  expect(
    directives.get('frame-ancestors'),
    `${context}: CSP must include frame-ancestors 'self'`
  ).toEqual(["'self'"]);
  expect(directives.get('object-src'), `${context}: CSP must include object-src 'none'`).toEqual([
    "'none'",
  ]);
  expect(directives.get('base-uri'), `${context}: CSP must include base-uri 'self'`).toEqual([
    "'self'",
  ]);
}

function assertBaselineSecurityHeaders(headers: AddHeaderDirective[], context: string): void {
  assertStrictCsp(findHeader(headers, 'Content-Security-Policy'), context);

  const requiredHeaders: Array<{ name: string; expectedValue: string }> = [
    { name: 'X-Frame-Options', expectedValue: 'SAMEORIGIN' },
    { name: 'X-Content-Type-Options', expectedValue: 'nosniff' },
    { name: 'X-XSS-Protection', expectedValue: '1; mode=block' },
    { name: 'Referrer-Policy', expectedValue: 'strict-origin-when-cross-origin' },
  ];

  for (const { name, expectedValue } of requiredHeaders) {
    const header = findHeader(headers, name);
    expect(header, `${context}: ${name} header must be defined`).toBeDefined();
    expect(header?.value, `${context}: ${name} must match expected value`).toBe(expectedValue);
    expect(header?.always, `${context}: ${name} must use "always"`).toBe(true);
  }
}

const currentDir = path.dirname(fileURLToPath(import.meta.url));
const nginxTemplatePath = path.resolve(currentDir, '../../../nginx.conf.template');

describe('regression/CAB-3147 portal nginx CSP and security headers', () => {
  const rawConfig = readFileSync(nginxTemplatePath, 'utf8');
  const parsed = parseNginxConfig(rawConfig);

  it('detects all expected location blocks so header checks cannot pass vacuously', () => {
    const patterns = parsed.locations.map((loc) => loc.pattern);

    expect(patterns).toContain('= /runtime-config.js');
    expect(patterns).toContain('/');
    expect(patterns).toContain('/health');
    expect(
      patterns.some((pattern) => pattern.startsWith('~*') && pattern.includes('(js|css|'))
    ).toBe(true);

    const locationsWithAddHeader = parsed.locations.filter((loc) => loc.addHeaders.length > 0);
    expect(locationsWithAddHeader.length).toBeGreaterThanOrEqual(4);
  });

  it('defines strict Content-Security-Policy and baseline security headers in the server block', () => {
    assertBaselineSecurityHeaders(parsed.serverAddHeaders, 'server block');
  });

  it('re-emits all required security headers in every location block that uses add_header', () => {
    const serverCsp = findHeader(parsed.serverAddHeaders, 'Content-Security-Policy')?.value;
    const locationsWithAddHeader = parsed.locations.filter((loc) => loc.addHeaders.length > 0);

    expect(locationsWithAddHeader.length).toBeGreaterThan(0);

    for (const loc of locationsWithAddHeader) {
      const label = `location ${loc.pattern}`;
      assertBaselineSecurityHeaders(loc.addHeaders, label);
      expect(
        findHeader(loc.addHeaders, 'Content-Security-Policy')?.value,
        `${label}: Content-Security-Policy should stay aligned with server block`
      ).toBe(serverCsp);
    }
  });

  it('allows no inline script', () => {
    const csp = findHeader(parsed.serverAddHeaders, 'Content-Security-Policy')?.value ?? '';
    expect(parseCspDirectives(csp).get('script-src')).toEqual(["'self'"]);
  });

  it('caches for a year only the files named after their content', () => {
    const cached = parsed.locations.find(({ body }) => body.includes('expires 1y'))?.pattern ?? '';
    const pattern = new RegExp(cached.replace('~* ', ''), 'i');

    expect('/assets/index-1VHPSY4r.js').toMatch(pattern);
    for (const name of readdirSync(path.resolve(currentDir, '../../../public'))) {
      expect(`/${name}`).not.toMatch(pattern);
    }
  });

  it('turns off unused browser features and hides the nginx version', () => {
    for (const { pattern, addHeaders } of parsed.locations.filter((l) => l.addHeaders.length)) {
      expect(findHeader(addHeaders, 'Permissions-Policy')?.value, pattern).toBe(
        'camera=(), microphone=(), geolocation=(), payment=()'
      );
      expect(findHeader(addHeaders, 'Content-Type'), pattern).toBeUndefined(); // sent twice
    }
    expect(parsed.serverDirectives).toContain('server_tokens off');
  });
});
