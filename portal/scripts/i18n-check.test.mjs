// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import {
  copyFileSync,
  mkdirSync,
  mkdtempSync,
  realpathSync,
  rmSync,
  symlinkSync,
  writeFileSync,
} from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { extractKeysFromSource } from './i18n-check.mjs';

test('resolves dotted keys against the literal hook namespace', () => {
  const keys = extractKeysFromSource(`
    const { t } = useTranslation('onboarding');
    t('chooseUseCase.title');
    t("chooseUseCase.subtitle");
  `);
  assert.deepEqual(
    [...keys],
    ['onboarding:chooseUseCase.title', 'onboarding:chooseUseCase.subtitle']
  );
});

test('qualifies identical keys per file before deduplication', () => {
  const catalog = extractKeysFromSource('const { t } = useTranslation("catalog"); t("title");');
  const apps = extractKeysFromSource("const { t } = useTranslation('apps'); t('title');");
  assert.deepEqual([...new Set([...catalog, ...apps])], ['catalog:title', 'apps:title']);
});

test('explicit prefixes override the hook and equivalent references count once', () => {
  const keys = extractKeysFromSource(`
    const { t } = useTranslation('usage', { useSuspense: false });
    t('title');
    t('usage:title');
    t('common:title');
  `);
  assert.deepEqual([...keys], ['usage:title', 'common:title']);
});

test('uses the first namespace in a literal array', () => {
  const keys = extractKeysFromSource(`
    const { t } = useTranslation(
      ['workspace', 'common']
    );
    t('title');
    t('common:nav.home');
  `);
  assert.deepEqual([...keys], ['workspace:title', 'common:nav.home']);
});

test('defaults to common without a static namespace', () => {
  for (const hook of [
    '',
    'useTranslation()',
    'useTranslation(ns)',
    "useTranslation('apps' + id)",
  ]) {
    assert.deepEqual([...extractKeysFromSource(`${hook}; t('nav.home')`)], ['common:nav.home']);
  }
});

test('keeps the exact count key for base locale validation and ignores dynamic keys', () => {
  const keys = extractKeysFromSource(`
    const { t } = useTranslation('apps');
    t('count', { count: applications.items.length });
    t(item.titleKey);
  `);
  assert.deepEqual([...keys], ['apps:count']);
});

function runNode(...args) {
  const result = spawnSync(process.execPath, args, { cwd: import.meta.dirname, encoding: 'utf8' });
  assert.ifError(result.error);
  return result;
}

function tempDir(t) {
  const dir = mkdtempSync(join(tmpdir(), 'i18n-check-'));
  t.after(() => rmSync(dir, { recursive: true, force: true }));
  return realpathSync(dir);
}

test('direct and symlink invocations print one summary and respect --fail-on-missing', (t) => {
  const root = tempDir(t);
  const checker = join(root, 'scripts', 'i18n-check.mjs');
  const link = join(root, 'check.mjs');
  mkdirSync(join(root, 'scripts'));
  copyFileSync(join(import.meta.dirname, 'i18n-check.mjs'), checker);
  symlinkSync(checker, link);
  symlinkSync(join(import.meta.dirname, '..', 'public'), join(root, 'public'), 'dir');
  mkdirSync(join(root, 'src'));
  writeFileSync(join(root, 'src', 'example.ts'), "t('fixture:missing');");

  for (const entry of [checker, link]) {
    for (const [flags, expectedStatus] of [
      [[], 0],
      [['--fail-on-missing'], 1],
    ]) {
      const { status, stdout, stderr } = runNode(entry, ...flags);
      assert.equal(status, expectedStatus, stderr);
      assert.equal(stdout.match(/i18n Check Summary/g)?.length ?? 0, 1, entry);
      assert.match(stderr, /fixture:missing/);
    }
  }
});

function assertSilentImport(...args) {
  const { status, stdout, stderr } = runNode(...args);
  assert.equal(status, 0, stderr);
  assert.equal(stdout, '');
  assert.equal(stderr, '');
}

test('importing from an unrelated script with the same filename stays silent', (t) => {
  const wrapper = join(tempDir(t), 'i18n-check.mjs');
  const checker = new URL('./i18n-check.mjs', import.meta.url);
  writeFileSync(wrapper, `import ${JSON.stringify(checker.href)};`);
  assertSilentImport(wrapper);
});

test('importing with absent or unresolvable argv[1] stays silent', (t) => {
  const args = ['--input-type=module', '-e', "import './i18n-check.mjs';"];
  assertSilentImport(...args);
  assertSilentImport(...args, join(tempDir(t), 'i18n-check.mjs'));
});
