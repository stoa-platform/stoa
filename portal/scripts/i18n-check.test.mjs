// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import assert from 'node:assert/strict';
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
