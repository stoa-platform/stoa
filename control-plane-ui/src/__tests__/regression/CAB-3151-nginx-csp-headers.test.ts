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
 * control-plane-api (CAB-2587).
 *
 * The policy allows no inline script and no inline style, so index.html loads
 * its theme script and splash screen styles from files in public/.
 *
 * The template is read with a small linear tokenizer instead of regular
 * expressions, so the SAST ESLint rules (security/detect-unsafe-regex,
 * security/detect-non-literal-regexp, security/detect-object-injection) stay
 * quiet on this file.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const UI_ROOT = join(__dirname, '..', '..', '..');

function readUiFile(relative: string): string {
  return readFileSync(join(UI_ROOT, relative), 'utf8');
}

const RAW_TEMPLATE = readUiFile('nginx.conf.template');
const INDEX_HTML = readUiFile('index.html');
const ENVSUBST_SCRIPT = readUiFile('docker-entrypoint.d/19-envsubst-custom.sh');

const STATIC_ASSETS = '~* \\.(js|css|png|jpg|jpeg|gif|ico|svg|woff|woff2|ttf|eot)$';
const SPA = '/';
const RUNTIME_CONFIG = '= /runtime-config.js';
const HEALTH = '/health';
const API = '/api/';

/** Locations that keep a dedicated header policy and must not be changed. */
const DEDICATED_LOCATIONS = [API];
/** Locations that define their own add_header and must repeat the security headers. */
const HEADER_LOCATIONS = [SPA, RUNTIME_CONFIG, STATIC_ASSETS, HEALTH];

interface Directive {
  name: string;
  args: string[];
  /** Child directives when the directive opens a `{ ... }` block. */
  block?: Directive[];
}

interface AddHeader {
  name: string;
  value: string;
  always: boolean;
}

interface MapBlock {
  source: string;
  entries: Map<string, string>;
}

/**
 * Parse nginx configuration into directives in one linear pass. Handles `#`
 * comments, quoted arguments (quotes removed, `""` kept as an empty argument),
 * envsubst `${NAME}` placeholders inside words and nested blocks. Escapes
 * inside quotes are not supported: the template has none, and an unbalanced
 * result throws instead of passing silently.
 */
function parseConfig(source: string): Directive[] {
  const root: Directive[] = [];
  const parents: Directive[][] = [];
  let current = root;
  let words: string[] = [];
  let word: string | null = null;
  let quote = '';
  let inComment = false;
  let inPlaceholder = false;

  for (const char of source) {
    if (inComment) {
      inComment = char !== '\n';
    } else if (inPlaceholder) {
      word = (word ?? '') + char;
      inPlaceholder = char !== '}';
    } else if (char === '{' && word !== null && word.endsWith('$')) {
      word += char;
      inPlaceholder = true;
    } else if (quote) {
      if (char === quote) quote = '';
      else word = (word ?? '') + char;
    } else if (char === '"' || char === "'") {
      quote = char;
      word = word ?? '';
    } else if (char === '#' && word === null) {
      inComment = true;
    } else if (char.trim() === '' || char === ';' || char === '{' || char === '}') {
      if (word !== null) words.push(word);
      word = null;
      if (char === ';' || char === '{') {
        const [name, ...args] = words;
        if (name === undefined) throw new Error(`Empty directive before "${char}"`);
        const directive: Directive = { name, args };
        current.push(directive);
        if (char === '{') {
          directive.block = [];
          parents.push(current);
          current = directive.block;
        }
        words = [];
      } else if (char === '}') {
        const parent = parents.pop();
        if (parent === undefined || words.length > 0) throw new Error('Unbalanced "}"');
        current = parent;
      }
    } else {
      word = (word ?? '') + char;
    }
  }
  if (quote || inPlaceholder || word !== null || words.length > 0 || parents.length > 0) {
    throw new Error('Unterminated nginx configuration');
  }
  return root;
}

function only<T>(items: T[], what: string): T {
  if (items.length !== 1) throw new Error(`Expected one ${what}, found ${items.length}`);
  return items[0];
}

function blockOf(directive: Directive): Directive[] {
  if (directive.block === undefined) throw new Error(`"${directive.name}" opens no block`);
  return directive.block;
}

/** Arguments of every `name` directive in `directives`. */
function argsOf(directives: Directive[], name: string): string[][] {
  return directives.filter((d) => d.name === name).map((d) => d.args);
}

/** `directives` and every directive nested in them. */
function flatten(directives: Directive[]): Directive[] {
  return directives.flatMap((d) => [d, ...flatten(d.block ?? [])]);
}

function addHeaders(directives: Directive[]): AddHeader[] {
  return argsOf(directives, 'add_header').map((args) => {
    const [name, value, flag, ...rest] = args;
    if (
      name === undefined ||
      value === undefined ||
      (flag !== undefined && flag !== 'always') ||
      rest.length > 0
    ) {
      throw new Error(`Malformed add_header: ${args.join(' ')}`);
    }
    return { name, value, always: flag === 'always' };
  });
}

function headerNamed(headers: AddHeader[], name: string): AddHeader | undefined {
  return headers.find((h) => h.name.toLowerCase() === name.toLowerCase());
}

const CONFIG = parseConfig(RAW_TEMPLATE);
const SERVER = blockOf(
  only(
    CONFIG.filter((d) => d.name === 'server'),
    'server block'
  )
);
const LOCATIONS = SERVER.filter((d) => d.name === 'location').map((d) => ({
  matcher: d.args.join(' '),
  body: blockOf(d),
}));
/** Server-level directives: the server block without its location blocks. */
const SERVER_LEVEL = SERVER.filter((d) => d.name !== 'location');

function location(matcher: string): Directive[] {
  return only(
    LOCATIONS.filter((l) => l.matcher === matcher),
    `"location ${matcher}" block`
  ).body;
}

/** `map <source> <variable> { <key> <value>; ... }` blocks, keyed by output variable. */
const MAPS = new Map(
  CONFIG.filter((d) => d.name === 'map').map((d): [string, MapBlock] => {
    const [source, variable, ...rest] = d.args;
    if (source === undefined || variable === undefined || rest.length > 0) {
      throw new Error(`Malformed map: ${d.args.join(' ')}`);
    }
    const entries = new Map(
      blockOf(d).map((entry): [string, string] => [
        entry.name,
        only(entry.args, `value for map key "${entry.name}"`),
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
      .map((directive): [string, string[]] => {
        const [name, ...sources] = directive.split(/\s+/);
        return [name.toLowerCase(), sources];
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
  expect(policy).not.toContain('unsafe-inline');
  expect(policy).not.toContain('*');

  const directives = parsePolicy(policy);
  expect(directives.get('default-src')).toEqual(["'self'"]);
  expect(directives.get('script-src')).toEqual(["'self'"]);
  expect(directives.get('style-src')).toEqual(["'self'"]);
  expect(directives.get('frame-ancestors')).toEqual(["'self'"]);
  expect(directives.get('object-src')).toEqual(["'none'"]);
  expect(directives.get('base-uri')).toEqual(["'self'"]);
}

describe('regression/CAB-3151', () => {
  it('parses comments, quoted arguments, placeholders and nested blocks', () => {
    expect(parseConfig(`a "x; y" ''; # b { c;\ng \${G} "\${H}";\nd { e f; }`)).toEqual([
      { name: 'a', args: ['x; y', ''] },
      { name: 'g', args: ['${G}', '${H}'] },
      { name: 'd', args: [], block: [{ name: 'e', args: ['f'] }] },
    ]);
    expect(() => parseConfig('a { b;')).toThrow('Unterminated');
    expect(() => parseConfig('a; }')).toThrow('Unbalanced');
  });

  describe('raw template', () => {
    // control-plane-api's CAB-2587 regression scans the whole file, comments included.
    it.each(['unsafe-inline', 'unsafe-eval', 'cdn.jsdelivr.net'])(
      'never mentions %s, not even in a comment',
      (needle) => {
        expect(RAW_TEMPLATE).not.toContain(needle);
      }
    );
  });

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
      expectSecurityHeaders(addHeaders(location(matcher)));
    });

    it('every other location that defines add_header repeats them too', () => {
      const withHeaders = LOCATIONS.filter(
        (l) => !DEDICATED_LOCATIONS.includes(l.matcher) && addHeaders(l.body).length > 0
      );
      expect(withHeaders.map((l) => l.matcher).sort()).toEqual([...HEADER_LOCATIONS].sort());
      for (const l of withHeaders) {
        expectSecurityHeaders(addHeaders(l.body));
      }
    });
  });

  describe('Cache-Control preservation', () => {
    it('keeps no-cache on the SPA shell', () => {
      const body = location(SPA);
      expect(argsOf(body, 'try_files')).toEqual([['$uri', '$uri/', '/index.html']]);
      expect(headerNamed(addHeaders(body), 'Cache-Control')).toEqual({
        name: 'Cache-Control',
        value: 'no-cache',
        always: true,
      });
    });

    it('keeps no-cache, no-store on runtime-config.js', () => {
      const body = location(RUNTIME_CONFIG);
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
      expect(argsOf(body, 'expires')).toEqual([['-1']]);
    });

    it('keeps the long-lived immutable cache on hashed static assets', () => {
      const body = location(STATIC_ASSETS);
      expect(headerNamed(addHeaders(body), 'Cache-Control')?.value).toBe('public, immutable');
      expect(argsOf(body, 'expires')).toEqual([['1y']]);
    });

    it('keeps the plain-text health check', () => {
      const body = location(HEALTH);
      expect(argsOf(body, 'return')).toEqual([['200', 'OK']]);
      expect(headerNamed(addHeaders(body), 'Content-Type')?.value).toBe('text/plain');
    });
  });

  describe('dedicated locations', () => {
    it('serves /logs and /logs/ through the SPA without a redirect or a separate upstream', () => {
      expect(LOCATIONS.map((l) => l.matcher)).toEqual(
        expect.not.arrayContaining([expect.stringContaining('/logs')])
      );
      const spa = location(SPA);
      expect(argsOf(spa, 'try_files')).toEqual([['$uri', '$uri/', '/index.html']]);
      for (const directive of ['return', 'rewrite', 'proxy_pass']) {
        expect(argsOf(SERVER_LEVEL, directive)).toEqual([]);
        expect(argsOf(spa, directive)).toEqual([]);
      }
      expectSecurityHeaders(addHeaders(spa));
    });

    it.each([
      'nginx.conf.template',
      'docker-entrypoint.d/19-envsubst-custom.sh',
      'Dockerfile',
      'k8s/deployment.yaml',
    ])('removes the logs upstream from %s', (file) => {
      expect(readUiFile(file)).not.toMatch(/LOGS_BACKEND_URL|\$logs_backend/);
    });

    it('/api/ adds no header, so control-plane-api keeps its per-route CSP', () => {
      const body = location(API);
      expect(argsOf(body, 'add_header')).toEqual([]);
      expect(argsOf(body, 'rewrite')).toEqual([['^/api(/.*)$', '$1', 'break']]);
      expect(argsOf(body, 'proxy_pass')).toEqual([['$api_backend']]);
    });
  });

  describe('relayed backends', () => {
    // nginx does not authenticate anyone, so a relay opens its backend to every visitor.
    it('relays requests to control-plane-api only', () => {
      const variables = new Map(
        argsOf(SERVER_LEVEL, 'set').map(([name, value]): [string, string] => [name, value])
      );
      const relays = flatten(CONFIG).filter((d) => d.name.endsWith('_pass'));
      expect(relays.map((d) => variables.get(d.args[0]) ?? d.args[0]).sort()).toEqual([
        '${API_BACKEND_URL}',
      ]);
    });
  });

  describe('index.html compatibility with the CSP', () => {
    const scripts = [...INDEX_HTML.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)].map((m) => ({
      attributes: m[1],
      body: m[2],
    }));
    const stylesheets = [...INDEX_HTML.matchAll(/<link\b([^>]*)>/g)]
      .map((m) => m[1])
      .filter((attributes) => /\brel="stylesheet"/.test(attributes))
      .map((attributes) => attributes.match(/\bhref="([^"]+)"/)?.[1] ?? '');

    it('has no inline script', () => {
      expect(scripts.length).toBeGreaterThan(0);
      for (const script of scripts) {
        expect(script.attributes).toMatch(/\bsrc="[^"]+"/);
        expect(script.body.trim()).toBe('');
      }
    });

    it('has no inline style', () => {
      expect(INDEX_HTML).not.toMatch(/<style\b/i);
      expect(INDEX_HTML).not.toMatch(/\sstyle\s*=/i);
      expect(stylesheets).toContain('/splash.css?v=__RUNTIME_CFG_V__');
    });

    it('cache-busts every unhashed classic script and stylesheet that nginx caches as immutable', () => {
      const classicScripts = scripts
        .filter((s) => !/\btype="module"/.test(s.attributes))
        .map((s) => s.attributes.match(/\bsrc="([^"]+)"/)?.[1] ?? '');
      expect(classicScripts.length).toBeGreaterThan(0);
      for (const url of [...classicScripts, ...stylesheets]) {
        expect(url).toMatch(/\?v=__RUNTIME_CFG_V__$/);
        const file = url.replace(/\?.*$/, '');
        expect(existsSync(join(UI_ROOT, 'public', file)), `public${file} exists`).toBe(true);
      }
    });
  });
});
