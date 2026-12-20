/**
 * Regression lock — CAB-3151 Console nginx security headers.
 *
 * // regression for CAB-3151
 *
 * nginx drops every server-level `add_header` in a location that defines its
 * own `add_header`. The console template therefore repeats the security
 * headers in each such location, next to its Cache-Control headers.
 *
 * The Content-Security-Policy is defined once, in a `map` keyed on
 * `$upstream_addr`. Responses that nginx serves itself get the policy. Proxied
 * responses get an empty value, and nginx does not send a header with an
 * empty value. `/api/` therefore keeps the per-route policy set by
 * control-plane-api (CAB-2587), and `/logs/` keeps its dedicated
 * frame-ancestors policy.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const UI_ROOT = join(__dirname, '..', '..', '..');

function readUiFile(relative: string): string {
  return readFileSync(join(UI_ROOT, relative), 'utf8');
}

const RAW_TEMPLATE = readUiFile('nginx.conf.template');
// Comments are dropped so that braces or directives quoted in them are ignored.
const TEMPLATE = RAW_TEMPLATE.replace(/#.*$/gm, '');
const INDEX_HTML = readUiFile('index.html');
const ENVSUBST_SCRIPT = readUiFile('docker-entrypoint.d/19-envsubst-custom.sh');

const STATIC_ASSETS = '~* \\.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2|ttf|eot)$';
const SPA = '/';
const RUNTIME_CONFIG = '= /runtime-config.js';
const HEALTH = '/health';
const LOGS = '/logs/';
const API = '/api/';

/** Locations that keep a dedicated header policy and must not be changed. */
const DEDICATED_LOCATIONS = [LOGS, API];
/** Locations that define their own add_header and must repeat the security headers. */
const HEADER_LOCATIONS = [SPA, RUNTIME_CONFIG, STATIC_ASSETS, HEALTH];

interface AddHeader {
  name: string;
  value: string;
  always: boolean;
}

interface Block {
  header: string;
  body: string;
  start: number;
  end: number;
}

/** Return every `<header> { ... }` block whose header matches `pattern`, braces balanced. */
function findBlocks(source: string, pattern: RegExp): Block[] {
  const blocks: Block[] = [];
  const matcher = new RegExp(pattern.source, 'g');
  let match: RegExpExecArray | null;
  while ((match = matcher.exec(source)) !== null) {
    const open = match.index + match[0].length - 1;
    let depth = 0;
    let close = -1;
    for (let i = open; i < source.length; i += 1) {
      if (source[i] === '{') depth += 1;
      if (source[i] === '}') depth -= 1;
      if (depth === 0) {
        close = i;
        break;
      }
    }
    if (close === -1) throw new Error(`Unbalanced block: ${match[0]}`);
    blocks.push({
      header: (match[1] ?? '').trim(),
      body: source.slice(open + 1, close),
      start: match.index,
      end: close + 1,
    });
    matcher.lastIndex = close + 1;
  }
  return blocks;
}

function unquote(value: string): string {
  return /^"[^"]*"$|^'[^']*'$/.test(value) ? value.slice(1, -1) : value;
}

function addHeaders(body: string): AddHeader[] {
  return [...body.matchAll(/\badd_header\s+(\S+)\s+("[^"]*"|[^\s;]+)(\s+always)?\s*;/g)].map(
    (m) => ({ name: m[1], value: unquote(m[2]), always: Boolean(m[3]) })
  );
}

function headerNamed(headers: AddHeader[], name: string): AddHeader | undefined {
  return headers.find((h) => h.name.toLowerCase() === name.toLowerCase());
}

const [SERVER] = findBlocks(TEMPLATE, /\bserver\s*()\{/);
const LOCATIONS = findBlocks(SERVER.body, /\blocation\s+([^{]+?)\s*\{/);

function location(matcher: string): Block {
  const found = LOCATIONS.filter((l) => l.header === matcher);
  if (found.length !== 1) {
    throw new Error(`Expected one "location ${matcher}" block, found ${found.length}`);
  }
  return found[0];
}

/** Server-level directives: the server body without its location blocks. */
const SERVER_LEVEL = LOCATIONS.reduceRight(
  (body, l) => body.slice(0, l.start) + body.slice(l.end),
  SERVER.body
);

/** Entries of `map <source> <variable> { ... }` blocks, keyed by output variable. */
const MAPS = new Map(
  findBlocks(TEMPLATE, /\bmap\s+(\S+\s+\S+)\s*\{/).map((block) => {
    const [source, variable] = block.header.split(/\s+/);
    const entries = new Map(
      [...block.body.matchAll(/("[^"]*"|'[^']*'|[^\s;"']+)\s+("[^"]*"|[^\s;"]+)\s*;/g)].map((m) => [
        unquote(m[1]),
        unquote(m[2]),
      ])
    );
    return [variable, { source, entries }];
  })
);

interface ResolvedPolicy {
  /** Value for responses nginx serves itself (no upstream). */
  served: string;
  /** Value for responses proxied to an upstream. */
  proxied: string;
}

/** Resolve a CSP add_header value: a literal, or a variable set by a map on $upstream_addr. */
function resolvePolicy(value: string): ResolvedPolicy {
  if (!value.startsWith('$')) return { served: value, proxied: value };
  const map = MAPS.get(value);
  if (!map) throw new Error(`No map defines ${value}`);
  expect(map.source).toBe('$upstream_addr');
  return { served: map.entries.get('') ?? '', proxied: map.entries.get('default') ?? '' };
}

function parsePolicy(policy: string): Map<string, string[]> {
  return new Map(
    policy
      .split(';')
      .map((directive) => directive.trim())
      .filter(Boolean)
      .map((directive) => {
        const [name, ...sources] = directive.split(/\s+/);
        return [name.toLowerCase(), sources] as [string, string[]];
      })
  );
}

function expectSecurityHeaders(headers: AddHeader[]): void {
  expect(headerNamed(headers, 'X-Content-Type-Options')).toEqual({
    name: 'X-Content-Type-Options',
    value: 'nosniff',
    always: true,
  });
  expect(headerNamed(headers, 'Referrer-Policy')).toEqual({
    name: 'Referrer-Policy',
    value: 'strict-origin-when-cross-origin',
    always: true,
  });
  const csp = headerNamed(headers, 'Content-Security-Policy');
  expect(csp, 'Content-Security-Policy add_header').toBeDefined();
  expect(csp?.always).toBe(true);
  expectStrictPolicy(resolvePolicy(csp?.value ?? '').served);
}

function expectStrictPolicy(policy: string): void {
  expect(policy).not.toBe('');
  // A header value cannot span lines.
  expect(policy).not.toMatch(/[\r\n]/);
  expect(policy).not.toContain('unsafe-eval');
  expect(policy).not.toContain('*');

  const directives = parsePolicy(policy);
  expect(directives.get('default-src')).toEqual(["'self'"]);
  expect(directives.get('script-src')).toEqual(["'self'"]);
  expect(directives.get('frame-ancestors')).toEqual(["'self'"]);
  expect(directives.get('object-src')).toEqual(["'none'"]);
  expect(directives.get('base-uri')).toEqual(["'self'"]);
  for (const source of directives.get('script-src') ?? []) {
    expect(source).not.toMatch(/^(http|data):/i);
  }
}

describe('regression/CAB-3151', () => {
  describe('server level', () => {
    it('sets nosniff, Referrer-Policy and a strict CSP with always', () => {
      expectSecurityHeaders(addHeaders(SERVER_LEVEL));
    });

    it('does not attach the console CSP to proxied responses', () => {
      const csp = headerNamed(addHeaders(SERVER_LEVEL), 'Content-Security-Policy');
      expect(resolvePolicy(csp?.value ?? '').proxied).toBe('');
    });

    it('only uses placeholders that the entrypoint passes to envsubst', () => {
      const allowed = new Set(
        [
          ...(ENVSUBST_SCRIPT.match(/envsubst\s+'([^']*)'/)?.[1] ?? '').matchAll(/\$\{(\w+)\}/g),
        ].map((m) => m[1])
      );
      const used = [...RAW_TEMPLATE.matchAll(/\$\{(\w+)\}/g)].map((m) => m[1]);
      expect(used.length).toBeGreaterThan(0);
      for (const name of used) {
        expect(allowed, `\${${name}} is not substituted by envsubst`).toContain(name);
      }
    });
  });

  describe('locations with their own add_header', () => {
    it.each(HEADER_LOCATIONS)('location %s repeats the security headers', (matcher) => {
      expectSecurityHeaders(addHeaders(location(matcher).body));
    });

    it('every other location that defines add_header repeats them too', () => {
      const withHeaders = LOCATIONS.filter(
        (l) => !DEDICATED_LOCATIONS.includes(l.header) && addHeaders(l.body).length > 0
      );
      expect(withHeaders.map((l) => l.header).sort()).toEqual([...HEADER_LOCATIONS].sort());
      for (const l of withHeaders) {
        expectSecurityHeaders(addHeaders(l.body));
      }
    });
  });

  describe('Cache-Control preservation', () => {
    it('keeps no-cache on the SPA shell', () => {
      const body = location(SPA).body;
      expect(body).toMatch(/try_files \$uri \$uri\/ \/index\.html;/);
      expect(headerNamed(addHeaders(body), 'Cache-Control')).toEqual({
        name: 'Cache-Control',
        value: 'no-cache',
        always: true,
      });
    });

    it('keeps no-cache, no-store on runtime-config.js', () => {
      const body = location(RUNTIME_CONFIG).body;
      const headers = addHeaders(body);
      expect(headerNamed(headers, 'Cache-Control')).toEqual({
        name: 'Cache-Control',
        value: 'no-cache, no-store, must-revalidate',
        always: true,
      });
      expect(headerNamed(headers, 'Pragma')).toEqual({
        name: 'Pragma',
        value: 'no-cache',
        always: true,
      });
      expect(body).toMatch(/\bexpires -1;/);
    });

    it('keeps the long-lived immutable cache on hashed static assets', () => {
      const body = location(STATIC_ASSETS).body;
      expect(headerNamed(addHeaders(body), 'Cache-Control')?.value).toBe('public, immutable');
      expect(body).toMatch(/\bexpires 1y;/);
    });

    it('keeps the plain-text health check', () => {
      const body = location(HEALTH).body;
      expect(body).toMatch(/return 200 'OK';/);
      expect(headerNamed(addHeaders(body), 'Content-Type')?.value).toBe('text/plain');
    });
  });

  describe('dedicated locations', () => {
    it('/logs/ keeps its single frame-ancestors policy', () => {
      const body = location(LOGS).body;
      const headers = addHeaders(body);
      expect(headers).toHaveLength(1);
      expect(headers[0].name).toBe('Content-Security-Policy');
      expect(headers[0].always).toBe(true);
      expect(headers[0].value).toMatch(/^frame-ancestors 'self'/);
      expect(headers[0].value).not.toContain(';');
      expect(body).toMatch(/proxy_hide_header X-Frame-Options;/);
      expect(body).toMatch(/proxy_pass \$logs_backend;/);
    });

    it('/api/ adds no header, so control-plane-api keeps its per-route CSP', () => {
      const body = location(API).body;
      expect(addHeaders(body)).toEqual([]);
      expect(body).not.toMatch(/\badd_header\b/);
      expect(body).toMatch(/rewrite \^\/api\(\/\.\*\)\$ \$1 break;/);
      expect(body).toMatch(/proxy_pass \$api_backend;/);
    });
  });

  describe('index.html compatibility with script-src', () => {
    const scripts = [...INDEX_HTML.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)].map((m) => ({
      attributes: m[1],
      body: m[2],
    }));

    it('has no inline script', () => {
      expect(scripts.length).toBeGreaterThan(0);
      for (const script of scripts) {
        expect(script.attributes).toMatch(/\bsrc="[^"]+"/);
        expect(script.body.trim()).toBe('');
      }
    });

    it('cache-busts every unhashed classic script that nginx caches as immutable', () => {
      const classic = scripts.filter((s) => !/\btype="module"/.test(s.attributes));
      expect(classic.length).toBeGreaterThan(0);
      for (const script of classic) {
        const src = script.attributes.match(/\bsrc="([^"]+)"/)?.[1] ?? '';
        expect(src).toMatch(/\?v=__RUNTIME_CFG_V__$/);
        const file = src.replace(/\?.*$/, '');
        expect(existsSync(join(UI_ROOT, 'public', file)), `public${file} exists`).toBe(true);
      }
    });
  });
});
