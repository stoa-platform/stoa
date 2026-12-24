/**
 * STOA Developer Portal Configuration
 *
 * Config resolution order: runtime (container env) > build-time (Vite) > fallback.
 * This allows a single Docker image to be deployed to any environment.
 *
 * - Runtime: window.__STOA_RUNTIME__ (injected by 19-envsubst-custom.sh at container startup)
 * - Build-time: import.meta.env.VITE_* (baked by Vite, used for npm run dev)
 * - Fallback: hardcoded defaults (production URLs)
 *
 * This portal uses a DIFFERENT Keycloak client (stoa-portal) from Console (control-plane-ui)
 * to allow different permission sets and redirect URIs.
 */

// Runtime config injected by container entrypoint (19-envsubst-custom.sh).
const rt = (typeof window !== 'undefined' &&
  (window as unknown as Record<string, unknown>).__STOA_RUNTIME__) as
  Record<string, string> | undefined;

/** Read a config value: runtime (container env) > build-time (Vite) > fallback */
const env = (key: string, fallback: string): string =>
  (rt && rt[key]) || import.meta.env[key] || fallback;

// Base domain - used to construct default URLs for all services
const BASE_DOMAIN = env('VITE_BASE_DOMAIN', 'gostoa.dev');

/** Service URL. A domain set at startup wins over a URL frozen in the image. */
const serviceUrl = (key: string, subdomain: string): string => {
  const derived = `https://${subdomain}.${BASE_DOMAIN}`;
  return rt?.VITE_BASE_DOMAIN ? rt[key] || derived : env(key, derived);
};

const flag = (key: string, byDefault: boolean): boolean =>
  byDefault ? env(key, '') !== 'false' : env(key, '') === 'true';

const positive = (key: string, fallback: number): number => {
  const value = Number(env(key, ''));
  return value > 0 ? value : fallback;
};

// Environment detection
const ENVIRONMENT = env('VITE_ENVIRONMENT', 'production');
const IS_DEV = ENVIRONMENT === 'dev' || ENVIRONMENT === 'development';

export const config = {
  // Base domain at root level for easy access
  baseDomain: BASE_DOMAIN,

  // Application metadata
  app: {
    title: env('VITE_APP_TITLE', 'STOA Developer Portal'),
    version: (import.meta.env.VITE_APP_VERSION || '').trim() || '0.0.0-dev',
    environment: ENVIRONMENT,
    isDev: IS_DEV,
    baseDomain: BASE_DOMAIN,
  },

  // MCP Gateway Configuration (primary API for this portal)
  mcp: {
    baseUrl: serviceUrl('VITE_MCP_URL', 'mcp'),
    timeout: positive('VITE_MCP_TIMEOUT', 30000),
  },

  // Control Plane API (for subscriptions, profile)
  // Direct connection to Control-Plane-API backend
  api: {
    baseUrl: serviceUrl('VITE_API_URL', 'api'),
    timeout: positive('VITE_API_TIMEOUT', 30000),
  },

  // Keycloak Configuration - DIFFERENT client from Console
  keycloak: {
    url: serviceUrl('VITE_KEYCLOAK_URL', 'auth'),
    realm: env('VITE_KEYCLOAK_REALM', 'stoa'),
    clientId: env('VITE_KEYCLOAK_CLIENT_ID', 'stoa-portal'), // Different from control-plane-ui
    get authority() {
      return `${this.url}/realms/${this.realm}`;
    },
  },

  // External Services (links)
  services: {
    console: {
      url: serviceUrl('VITE_CONSOLE_URL', 'console'),
    },
    docs: {
      url: serviceUrl('VITE_DOCS_URL', 'docs'),
    },
  },

  // Portal Mode (production vs non-production)
  portalMode: env('VITE_PORTAL_MODE', 'production') as 'production' | 'non-production',

  // Feature Flags
  features: {
    enableMCPTools: flag('VITE_ENABLE_MCP_TOOLS', true),
    enableSubscriptions: flag('VITE_ENABLE_SUBSCRIPTIONS', true),
    enableAPICatalog: flag('VITE_ENABLE_API_CATALOG', true), // Enabled by default
    enableApplications: flag('VITE_ENABLE_APPLICATIONS', true), // Consumer apps
    enableAPITesting: flag('VITE_ENABLE_API_TESTING', true), // Sandbox testing
    enableDebug: flag('VITE_ENABLE_DEBUG', false),
    enableGateways: flag('VITE_ENABLE_GATEWAYS', true),
    enableI18n: flag('VITE_ENABLE_I18N', true),
    enableMarketplace: flag('VITE_ENABLE_MARKETPLACE', true),
    enableNotifications: flag('VITE_ENABLE_NOTIFICATIONS', true),
    enableAuditLog: flag('VITE_ENABLE_AUDIT_LOG', true),
    enableFavorites: flag('VITE_ENABLE_FAVORITES', true),
    enableRateLimits: flag('VITE_ENABLE_RATE_LIMITS', true),
    enableAPIComparison: flag('VITE_ENABLE_API_COMPARISON', true),
  },

  // API Testing Configuration
  testing: {
    gatewayBaseUrl: env('VITE_TEST_GATEWAY_URL', ''),
    // Available environments for this portal instance
    availableEnvironments: env('VITE_AVAILABLE_ENVIRONMENTS', 'prod')
      .split(',')
      .map((name) => name.trim())
      .filter(Boolean),
    // Ask before sending a request to production, unless explicitly disabled
    requireSandboxConfirmation: flag('VITE_REQUIRE_SANDBOX_CONFIRMATION', true),
  },

  // Grafana Analytics (embedded dashboards, role-gated)
  grafana: {
    url: env('VITE_GRAFANA_URL', ''),
  },

  // Error tracking (disabled when empty)
  errorTracking: {
    endpoint: env('VITE_ERROR_TRACKING_ENDPOINT', ''),
  },

  // UI Configuration
  ui: {
    itemsPerPage: positive('VITE_ITEMS_PER_PAGE', 20),
    refreshInterval: positive('VITE_REFRESH_INTERVAL', 30000),
  },
};

export default config;
