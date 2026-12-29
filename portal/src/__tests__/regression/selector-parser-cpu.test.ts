// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import path from 'node:path';
import { describe, expect, it } from 'vitest';

const portal = path.resolve(__dirname, '../../..');
const lock = JSON.parse(readFileSync(path.join(portal, 'package-lock.json'), 'utf8'));
const copies = Object.keys(lock.packages).filter((dir) => dir.endsWith('/postcss-selector-parser'));

describe('regression/selector parser', () => {
  // CVE-2026-144684: before 6.1.6 and 7.1.8, this selector takes several seconds
  it('reads a crafted selector at once, in every locked copy', () => {
    const load = createRequire(import.meta.url);
    for (const copy of copies) {
      const parser = load(path.join(portal, copy));
      const start = performance.now();
      parser().astSync(`.a${'( )'.repeat(8000)}`);
      expect(performance.now() - start, copy).toBeLessThan(1000);
    }
  });
});
