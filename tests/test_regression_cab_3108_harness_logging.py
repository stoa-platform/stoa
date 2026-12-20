# Copyright 2026 STOA Platform Authors
# SPDX-License-Identifier: Apache-2.0
"""Exercise harness output offline with synthetic responses and in-memory files."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

RUNNER = r"""
const assert = require('node:assert/strict');
const marker = 'synthetic-detail';
const env = new Proxy({}, {get: () => marker});
const calls = [];
const capture = (...args) => calls.push(args);
const noop = () => {};

function load(file, dependencies, entry = '') {
  // Supply only the test doubles below, without loading Playwright or k6.
  let source = require('node:fs').readFileSync(file, 'utf8')
    .replace(/^import .*;$/gm, '').replace(/^export default /gm, 'void ')
    .replace(/^export /gm, '')
    .replace('import.meta.url', 'file');
  if (file.endsWith('.ts')) {
    const strip = require('node:module').stripTypeScriptTypes;
    if (strip) source = strip(source);
    else {
      const ts = require('./e2e/node_modules/typescript');
      source = ts.transpile(source, {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext});
    }
  }
  return require('node:vm').runInNewContext(source + '\n' + entry, {
    file, Buffer, console: {log: capture, warn: capture, error: capture},
    process: {env, exit: assert.fail},
    ...dependencies,
  });
}
"""


def run_node(script):
    subprocess.run(
        ["node", "--input-type=commonjs"],
        input=RUNNER + "\n(async () => {\n" + script + "\n})();",
        text=True,
        cwd=ROOT,
        check=True,
        timeout=15,
    )


def test_regression_cab3108_seeder_failures():
    run_node(r"""
    const Seeder = load('e2e/fixtures/data-seeder.ts', {}, 'DataSeeder');
    const reply = code => ({
      status: () => code, ok: () => code === 200, text: () => marker,
      json: () => ({access_token: marker, name: marker}),
    });
    const denied = new Seeder({post: () => reply(401)});
    await assert.rejects(denied.seed(marker), /^Error: Auth failed \(401\)$/);
    const codes = [200, 409, 400, 400, 503, 503, 403];
    const state = await new Seeder({post: () => reply(codes.shift())}).seed(marker);
    assert.equal(state.apis.length, 1);
    assert.deepEqual(calls, [
      ['API creation failed (400)'], ['API creation failed (400)'],
      ['MCP server creation failed (503)'], ['MCP server creation failed (503)'],
      ['Subscription creation failed (403)'],
    ]);
    """)


def test_regression_cab3108_k6_failure():
    run_node(r"""
    const getToken = load('tests/load/k6/lib/auth.js', {
      getEnv: () => ({}), __ENV: env,
      http: {post: () => ({status: 502, body: marker})},
      check: () => false, fail: message => { throw Error(message); },
    }, 'getAccessToken');
    assert.throws(getToken, /^Error: Failed to obtain access token$/);
    assert.deepEqual(calls, [['Token request failed (502)']]);
    """)


def test_regression_cab3108_console_and_summary():
    run_node(r"""
    const encode = obj => Buffer.from(JSON.stringify(obj)).toString('base64url');
    const claims = {sub: marker, email: marker, scope: marker, realm_access: {roles: [marker]}};
    const token = [encode({}), encode(claims), marker].join('.');
    const response = {url: () => marker + '/apis', status: () => 403, statusText: () => marker,
      headers: () => ({'www-authenticate': marker}), text: () => marker};
    const authorization = 'Bearer ' + token;
    const listeners = {};
    let attempts = 0;
    const page = {
      on: (event, fn) => listeners[event] = fn,
      goto: async () => {
        listeners.request({url: response.url, headers: () => ({authorization})});
        await listeners.response(response);
      },
      locator: () => ({first: () => ({isVisible: async () => false}), click: noop, fill: noop}),
      waitForLoadState: noop, waitForURL: noop, waitForSelector: noop, waitForTimeout: noop,
      screenshot: noop, url: response.url, title: response.url, textContent: response.text,
      content: response.text, evaluate: () => ({[marker]: marker, _extractedToken: token}),
      request: {fetch: async () => {
        if (++attempts === 1) throw Error(marker);
        return {...response, status: () => 200};
      }},
    };
    const context = {newPage: () => page, cookies: () => [], close: noop};
    let report;
    const dependencies = {
      chromium: {launch: () => ({newContext: () => context, close: noop})},
      path: require('node:path'), fileURLToPath: file => file,
      fs: {mkdirSync: noop, existsSync: () => false, appendFileSync: noop,
        writeFileSync: (file, data) => { if (file.endsWith('DIAGNOSTIC-REPORT.md')) report = data; }},
    };
    const diagnostic = 'e2e/tests/diagnostic-cab1039.ts';
    await load(diagnostic, dependencies);
    assert.deepEqual(calls, [
      'Phase 1: Diagnostic setup', 'Phase 2: Login', 'JWT captured', 'Network error (403)',
      'Phase 2: Catalog navigation', 'JWT captured', 'Network error (403)', 'Access denied: false',
      'Phase 3: Direct API checks', 'Token present', 'Stored JWT decoded', 'API check 1 failed',
      'API check 2: 200', 'API check 3: 200', 'API check 4: 200', 'Navigation errors: 1',
      'Phase 4: Diagnostic summary', 'Diagnostic complete: JWT_MISSING_VIEWER_ROLE',
    ].map(line => [line]));
    assert.deepEqual(report.trim().split('\n'), [
      '# CAB-1039 diagnostic summary', '- Status: JWT_MISSING_VIEWER_ROLE',
      '- Network errors: 2', '- Navigation errors: 1', '- Redirected: false', '- Access denied: false',
    ]);

    calls.length = 0;
    dependencies.chromium.launch = async () => { throw Error(marker); };
    let exitCode;
    dependencies.process = {env, exit: code => { exitCode = code; }};
    await load(diagnostic, dependencies);
    assert.equal(exitCode, 1);
    assert.deepEqual(calls, [['Phase 1: Diagnostic setup'], ['Diagnostic failed']]);
    """)
