import js from '@eslint/js';
import tsPlugin from '@typescript-eslint/eslint-plugin';
import { defineConfig, globalIgnores } from 'eslint/config';
import reactHooks from 'eslint-plugin-react-hooks';
import reactRefresh from 'eslint-plugin-react-refresh';
import globals from 'globals';

const AXIOS_IMPORT_RESTRICTION = {
  name: 'axios',
  message:
    'Import httpClient from services/http (or a domain client from services/api/<domain>). Direct axios use is confined to services/http/.',
};

export default defineConfig([
  // `**/dist/` keeps the any-depth matching of the former eslintrc `dist` pattern.
  globalIgnores(['**/dist/', 'eslint.config.js', 'eslint.security.config.js']),
  {
    // `npm run lint` no longer passes `--ext ts,tsx`: these `files` patterns
    // are what select the TypeScript sources under src/.
    files: ['**/*.{ts,tsx}'],
    extends: [js.configs.recommended, tsPlugin.configs['flat/recommended']],
    languageOptions: {
      ecmaVersion: 2020,
      globals: globals.browser,
    },
    plugins: {
      'react-hooks': reactHooks,
      'react-refresh': reactRefresh,
    },
    rules: {
      // Same two rules as the eslint-plugin-react-hooks v5 `recommended`
      // preset. The v7 preset also enables the React Compiler rules, which
      // are deliberately left out to keep the previous scope.
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      // Added to eslint:recommended in ESLint 10. Satisfying it means passing
      // `{ cause }` to `new Error()`, which the ES2020 `lib` of tsconfig.json
      // does not type and which changes the errors thrown by the pages.
      'preserve-caught-error': 'off',
      'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
      '@typescript-eslint/no-explicit-any': 'warn',
      '@typescript-eslint/no-unused-vars': [
        'error',
        { argsIgnorePattern: '^_', varsIgnorePattern: '^_', caughtErrorsIgnorePattern: '^_' },
      ],
    },
  },
  {
    files: ['**/*.test.ts', '**/*.test.tsx'],
    rules: {
      '@typescript-eslint/no-explicit-any': 'off',
    },
  },
  {
    // UI-2: consumer-code import hygiene.
    //
    // (1) axios (UI-2 bonus): must stay confined to services/http/.
    //     Everyone else goes through services/api/<domain>.ts or
    //     services/api (legacy façade).
    //
    // (2) services/http/{auth,refresh,interceptors} (UI-2 P2-7): internals
    //     private to services/http/** and the services/api.ts façade.
    //     Consumer code must use apiService for auth state mutations.
    //
    // services/http/** itself is whitelisted via `ignores` (formerly
    // `excludedFiles`; it only applies to this block); tests and
    // services/api.ts get a looser variant in the next block below.
    files: ['src/**/*.ts', 'src/**/*.tsx'],
    ignores: [
      'src/services/http/**',
      'src/services/api.ts',
      'src/__tests__/**',
      'src/test/**',
      '**/*.test.ts',
      '**/*.test.tsx',
    ],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          paths: [AXIOS_IMPORT_RESTRICTION],
          patterns: [
            {
              group: [
                '@/services/http/auth',
                '@/services/http/refresh',
                '@/services/http/interceptors',
                '*/services/http/auth',
                '*/services/http/refresh',
                '*/services/http/interceptors',
              ],
              message:
                'HTTP auth internals are private to services/http/**. Use apiService façade (services/api.ts) for auth state mutations.',
            },
          ],
        },
      ],
    },
  },
  {
    // UI-2 P2-7 bis: tests outside services/http/ and the services/api.ts
    // façade can touch HTTP auth internals directly (canary regression
    // coverage + façade delegation), but they still get the axios ban.
    // Tests INSIDE services/http/ are exempt from both rules — they need
    // to drive a real axios instance through the interceptors.
    files: [
      'src/services/api.ts',
      'src/__tests__/**/*.ts',
      'src/__tests__/**/*.tsx',
      'src/test/**/*.ts',
      'src/test/**/*.tsx',
      'src/**/*.test.ts',
      'src/**/*.test.tsx',
    ],
    ignores: ['src/services/http/**'],
    rules: {
      'no-restricted-imports': [
        'error',
        {
          paths: [AXIOS_IMPORT_RESTRICTION],
        },
      ],
    },
  },
  {
    // UI-2 P0-7: hooks that make authenticated HTTP calls must route through
    // httpClient so the refresh interceptor handles 401s. Legitimate
    // unauthenticated use (health probes, cross-origin no-cors) requires
    // an explicit eslint-disable-next-line with justification.
    files: ['src/hooks/**/*.ts', 'src/hooks/**/*.tsx'],
    rules: {
      'no-restricted-globals': [
        'error',
        {
          name: 'fetch',
          message:
            'Use httpClient from services/http for authenticated requests. If legitimate unauthenticated usage (health probes), add eslint-disable-next-line with justification.',
        },
      ],
    },
  },
]);
