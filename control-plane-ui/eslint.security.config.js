// Dedicated flat config for the JavaScript SAST job of
// .github/workflows/security-scan.yml (sast-javascript). The workflow loads it
// with `--config eslint.security.config.js --no-config-lookup`, so the project
// lint config (eslint.config.js) is not merged in: only security rules run.
//
// The rules below form the blocking gate. The non-blocking report step adds its
// wider security rule set on the command line (`--rule`) on top of this file.
import tsPlugin from '@typescript-eslint/eslint-plugin';
import tsParser from '@typescript-eslint/parser';
import { defineConfig } from 'eslint/config';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import security from 'eslint-plugin-security';

export default defineConfig([
  {
    files: ['**/*.{ts,tsx}'],
    languageOptions: {
      parser: tsParser,
      sourceType: 'module',
    },
    plugins: {
      security,
      // Registered without enabling any of their rules, so that inline
      // `eslint-disable` comments naming project lint rules resolve instead of
      // failing with "Definition for rule ... was not found".
      '@typescript-eslint': tsPlugin,
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    linterOptions: {
      // Those disable comments target rules this config does not enable; do
      // not report them as unused (ESLint 10 defaults to "warn").
      reportUnusedDisableDirectives: 'off',
    },
    rules: {
      'security/detect-eval-with-expression': 'error',
      'security/detect-unsafe-regex': 'error',
    },
  },
]);
