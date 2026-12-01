# Console UI (Control Plane)

## Overview
React admin console for API Providers. Manage tenants, APIs, deployments, subscriptions, gateways, and platform configuration.

## Tech Stack
- React 19, TypeScript, Vite
- TanStack React Query 5, Zustand (state), Axios
- react-oidc-context (Keycloak auth), oidc-client-ts
- Tailwind CSS 3.4, Lucide icons
- vitest + React Testing Library

## Directory Structure
```
src/
├── main.tsx             # Vite entry point
├── App.tsx              # Root component with routing
├── config.ts            # Keycloak OIDC config
├── components/          # Reusable UI components (Layout, SyncStatusBadge, etc.)
├── pages/               # Page modules (Tenants, APIs, Deployments, Gateways, etc.)
├── services/            # API client (api.ts)
├── hooks/               # Custom React hooks
├── contexts/            # Auth/OIDC context
└── types/               # TypeScript type definitions
```

## Development
```bash
npm install
npm start               # Dev server (Vite)
npm run test            # vitest
npm run lint            # eslint (configured max-warnings)
npm run format:check    # prettier
npm run build           # Production build
```

## Key Patterns
- Functional components + hooks only
- Keycloak OIDC via react-oidc-context
- TanStack Query for server state
- Zustand for client state
- Path alias: `@/*` maps to `src/*`

## Dependencies
- **Depends on**: control-plane-api (REST API), Keycloak (auth)
- **Depended on by**: nothing (end-user UI)

## OIDC Client
- Client ID: `control-plane-ui`
- Session storage: `sessionStorage` (not localStorage)

## Rules

See the [TypeScript style guide](../.claude/docs/code-style-typescript.md) and [testing standards](../.claude/docs/testing-standards.md).

- Prettier uses a line length of 100, single quotes, semicolons, ES5 trailing commas and LF.
- Keep the documented ESLint ratchet at 100 warnings. The current [package script](package.json) uses 110.
- Use functional components and hooks with React Strict Mode and Node 20.
- Use Vitest. The path alias `@/*` maps to `src/*`.
- `tsconfig.app.json` excludes `**/*.test.ts(x)`. Build with `tsc -p tsconfig.app.json`.
- Test RBAC-conditional components with all four personas (`cpi-admin`, `tenant-admin`, `devops`, `viewer`).
- Use `createAuthMock` and `renderWithProviders` from `src/test/helpers.tsx`. Keep `vi.mock('AuthContext')` out of individual tests.
- Reinitialize mocks in `beforeEach`. `vi.clearAllMocks()` clears call history and leaves implementations in place.
- Use MSW to intercept fetch while keeping the boundary under test real.
- Add `data-testid` to new components using `<section>-<element>[-<variant>]`.
- Update golden baselines in the same PR as any visual UI change.
