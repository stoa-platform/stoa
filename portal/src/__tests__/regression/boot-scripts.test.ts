// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { readFileSync } from 'node:fs';
import path from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const read = (file: string) => readFileSync(path.resolve(__dirname, '../../..', file), 'utf8');

describe('regression/scripts that run before the application', () => {
  beforeEach(() => {
    localStorage.clear();
    document.documentElement.className = '';
    document.head.replaceChildren();
  });
  afterEach(() => vi.restoreAllMocks());

  it('are files, loaded in order before the first paint', () => {
    const page = new DOMParser().parseFromString(read('index.html'), 'text/html');
    expect([...page.scripts].map((script) => script.outerHTML)).toEqual([
      '<script src="/runtime-config.js"></script>',
      '<script src="/theme-init.js"></script>',
      '<script src="/pkce-loader.js"></script>',
      '<script type="module" src="/src/main.tsx"></script>',
    ]);
  });

  it.each([
    ['dark', false, true],
    ['light', true, false],
    [null, true, true],
    [null, false, false],
  ])('theme %s saved, dark system %s: dark page %s', (saved, systemIsDark, dark) => {
    if (saved) localStorage.setItem('stoa-theme', saved);
    vi.spyOn(window, 'matchMedia').mockReturnValue({ matches: systemIsDark } as MediaQueryList);

    new Function(read('public/theme-init.js'))();
    expect(document.documentElement.classList.contains('dark')).toBe(dark);
  });

  it.each([
    [false, 'portal.stoa.local', 1],
    [false, 'portal.localhost', 1],
    [false, 'localhost', 1],
    [false, 'portal.acme.test', 0],
    [true, 'localhost', 0],
  ])('secure context %s on %s: loads the PKCE polyfill %i time', (isSecureContext, hostname, n) => {
    const run = new Function('window', 'location', read('public/pkce-loader.js'));
    run({ isSecureContext }, { hostname });
    expect(document.head.querySelectorAll('script[src="/pkce-polyfill.js"]')).toHaveLength(n);
  });
});
