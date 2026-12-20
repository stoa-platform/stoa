# Developer Portal

## Overview
React portal for API Consumers. Browse API catalog, subscribe to APIs, test endpoints, manage API keys, and view documentation.

## Tech Stack
- React 19, TypeScript, Vite
- TanStack React Query, Axios
- react-oidc-context (Keycloak auth), oidc-client-ts
- Tailwind CSS, Lucide icons
- vitest + React Testing Library

## Directory Structure
```
src/
├── main.tsx             # Vite entry point
├── App.tsx              # Root component with routing
├── config.ts            # Keycloak OIDC config
├── components/          # 14 component directories
├── pages/               # Pages (Subscriptions, APIs, Tests, Documentation, etc.)
├── services/            # 17 service files (catalog, subscription, integration, etc.)
├── hooks/               # 10+ custom hooks
├── contexts/            # Auth context
├── types/               # TypeScript types
└── utils/               # Helper utilities
```

## Development
```bash
npm install
npm run dev             # Dev server (Vite)
npm run test            # vitest
npm run test:coverage   # vitest with coverage
npm run lint            # eslint (max-warnings 0)
npm run format:check    # prettier
npm run build           # Production build
```

## Differences from Console UI
- Consumer-facing (catalog, subscriptions) vs. Provider-facing (admin, deployments)
- More services (17 vs 7) — richer API integration
- Has `utils/` directory
- Zero-warning lint threshold
- No Zustand — uses Context/Hooks for state

## Dependencies
- **Depends on**: control-plane-api (REST API), Keycloak (auth)
- **Depended on by**: nothing (end-user UI)

## OIDC Client
- Client ID: `stoa-portal`
- Session storage: `sessionStorage`

## Rules

See the [TypeScript style guide](../.claude/docs/code-style-typescript.md) and [testing standards](../.claude/docs/testing-standards.md).

- Prettier uses a line length of 100, single quotes, semicolons, ES5 trailing commas and LF.
- ESLint allows zero warnings and runs the jsx-a11y plugin.
- Use functional components and hooks with React Strict Mode and Node 20.
- Use Vitest. The path alias `@/*` maps to `src/*`. Build with `tsc -p tsconfig.app.json`.
- Add tests for each new component in the same PR.
- Use `createAuthMock` and `renderWithProviders` from `src/test/helpers.tsx`. Keep mocks out of individual tests.
- Reinitialize mocks in `beforeEach`. `vi.clearAllMocks()` clears call history and leaves implementations in place.
- Use MSW to intercept fetch while keeping the boundary under test real.
- Add `data-testid` to components. Update golden baselines in the same PR as any visual change.
