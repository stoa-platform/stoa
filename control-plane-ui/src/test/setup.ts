import '@testing-library/jest-dom';
import { vi } from 'vitest';
import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';

// Initialize i18n for tests with inline English resources
i18n.use(initReactI18next).init({
  lng: 'en',
  fallbackLng: 'en',
  ns: ['common'],
  defaultNS: 'common',
  initImmediate: false,
  interpolation: { escapeValue: false },
  resources: {
    en: {
      common: {
        a11y: {
          mainNavigation: 'Main navigation',
          openNavigation: 'Open navigation',
          closeNavigation: 'Close navigation',
          skipToMain: 'Skip to main content',
        },
        nav: {
          overview: 'Overview',
          dashboard: 'Dashboard',
          operations: 'Operations',
          myUsage: 'My Usage',
          business: 'Business',
          apiCatalog: 'API Catalog',
          tenants: 'Tenants',
          apis: 'APIs',
          aiTools: 'AI Tools',
          externalMcpServers: 'External MCP Servers',
          applications: 'Applications',
          consumers: 'Consumers',
          aiMcp: 'AI & MCP',
          access: 'Access',
          backendApis: 'Backend Services',
          apiKeys: 'API Keys',
          gateway: 'Gateway',
          status: 'Status',
          registry: 'Registry',
          modes: 'Modes',
          deployments: 'Deployments',
          drift: 'Drift',
          metrics: 'Metrics',
          federation: 'Federation',
          skills: 'Skills',
          insights: 'Insights',
          identity: 'Identity',
          apiMonitoring: 'API Monitoring',
          monitoring: 'Monitoring',
          errorSnapshots: 'Error Snapshots',
          executions: 'Executions',
          observability: 'Observability',
          gateways: 'Gateways',
          gatewaysOverview: 'Gateway overview',
          gatewayHealth: 'Gateway Health',
          liveCalls: 'Live Calls',
          securityGuardrails: 'Security & Guardrails',
          callFlow: 'Call Flow',
          logs: 'Logs',
          governance: 'Governance',
          shadowDiscovery: 'Shadow Discovery',
          tokenOptimizer: 'Token Optimizer',
          policies: 'Policies',
          auditLog: 'Audit Log',
          workflows: 'Workflows',
          audienceGovernance: 'Audience Governance',
          audience: 'Audience',
          analytics: 'Usage Analytics',
          aiFactory: 'AI Factory',
          aiOps: 'AI Ops',
          platformStatus: 'Platform Status',
          gatewayOverview: 'Overview',
          usersAccess: 'Users & Access',
          credentials: 'Credentials',
          configSync: 'Config Sync',
          backendHealth: 'Backend Health',
          apiAccessRules: 'API Access Rules',
          admin: 'Admin',
          settings: 'Settings',
          chatSettings: 'Chat Settings',
          mcpServers: 'MCP Servers',
          subscriptions: 'Subscriptions',
          credentialMappings: 'Credential Mappings',
          proxyOwner: 'Proxy Owner',
          apiTraffic: 'API Traffic',
          llmCost: 'LLM Cost',
          diagnostics: 'Diagnostics',
          securityPosture: 'Security Posture',
          promotions: 'Promotions',
          contracts: 'Contracts',
          webhooks: 'Webhooks',
          prospects: 'Prospects',
          accessRequests: 'Access Requests',
          users: 'Users',
          platformSettings: 'Platform Settings',
          roles: 'Roles',
        },
        layout: {
          controlPlane: 'Control Plane',
          environment: 'Environment',
          tenant: 'Tenant',
          selectTenant: 'Select tenant',
          apiError: 'Cannot connect to the STOA API. Some features may be unavailable.',
        },
        commandPalette: {
          createNewApi: 'Create New API',
          createNewApiDesc: 'Add a new API definition',
          createNewTenant: 'Create New Tenant',
          createNewTenantDesc: 'Add a new tenant',
          logoutDesc: 'Sign out of your account',
          switchToLight: 'Switch to Light Mode',
          switchToDark: 'Switch to Dark Mode',
          currentlyIn: 'Currently in {{theme}} mode',
          navigateTo: 'Navigate to {{name}}',
          goTo: 'Go to {{name}}',
        },
        dashboard: {
          title: 'Dashboard',
          welcome: 'Welcome to STOA Control Plane',
          hello: 'Hello, {{name}}!',
          metricsUnavailable: 'Metrics unavailable: no data received from Prometheus.',
          quickActions: {
            apis: 'APIs',
            apisDesc: 'Manage API definitions and deployments',
            aiTools: 'AI Tools',
            aiToolsDesc: 'Browse MCP tools catalog',
            applications: 'Applications',
            applicationsDesc: 'Manage consumer applications',
            deployments: 'Deployments',
            deploymentsDesc: 'View deployment history',
          },
          quickLinks: 'Quick Links',
          gettingStarted: 'Getting Started',
        },
        common: {
          loading: 'Loading...',
          error: 'An error occurred',
          retry: 'Retry',
          save: 'Save',
          cancel: 'Cancel',
          delete: 'Delete',
          edit: 'Edit',
          create: 'Create',
          search: 'Search...',
          noResults: 'No results found',
          viewAll: 'View all',
          logout: 'Logout',
          readOnly: 'Read-only',
          fullAccess: 'Full access',
          refresh: 'Refresh',
          close: 'Close',
          confirm: 'Confirm',
          name: 'Name',
          description: 'Description',
          status: 'Status',
          actions: 'Actions',
          version: 'Version',
          tenant: 'Tenant',
          allStatus: 'All Status',
          previous: 'Previous',
          next: 'Next',
          pageOf: 'Page {{current}} of {{total}}',
          showingResults: 'Showing {{from}} to {{to}} of {{total}} results',
          clearFilters: 'Clear filters',
          noDescription: 'No description',
          lastUpdated: 'Last Updated:',
          documentation: 'Documentation',
          viewDetails: 'View resource details',
          andMore: '... and {{count}} more',
          connected: 'Connected',
          disconnected: 'Disconnected',
          unknown: 'Unknown',
          unavailable: 'Unavailable',
          active: 'Active',
          suspended: 'Suspended',
          pending: 'Pending',
          blocked: 'Blocked',
        },
        screenNotAvailable: {
          title: 'Screen not available',
          description: 'This screen is not part of this console, or the address is incorrect.',
          backToDashboard: 'Back to the dashboard',
        },
        login: {
          invitationOnly: 'Access is by invitation only. Ask an administrator for access.',
          title: 'STOA Control Plane',
          subtitle: 'Multi-tenant API Management',
          button: 'Login with Keycloak',
        },
        tenants: {
          title: 'Tenants',
          subtitle: 'View tenant organizations',
          noTenants: 'No tenants found',
          noTenantsDesc:
            'Tenants are managed via GitOps configuration in the iam/tenants.yaml file.',
          failedToLoad: 'Failed to load tenants',
          tenantId: 'Tenant ID:',
          created: 'Created:',
          gitopsNote: 'Tenant Management',
          gitopsNoteDesc:
            'Tenant creation and IAM configuration is managed via the GitOps repository. See the <code>iam/tenants.yaml</code> file for tenant definitions.',
          managedViaGitops: 'Tenant management via GitOps (Phase 2)',
        },
        apis: {
          title: 'APIs',
          subtitle: 'Manage API definitions across all tenants',
          noApis: 'No APIs found',
          failedToLoad: 'Failed to load APIs',
          createApi: 'Create API',
        },
        applications: {
          title: 'Applications',
          subtitle: 'Manage consumer applications and API subscriptions',
          noApplications: 'No applications found',
        },
        consumers: {
          title: 'Consumers',
          subtitle: 'API consumers with mTLS certificate bindings',
          noConsumers: 'No consumers yet',
        },
        deployments: {
          title: 'Deployments',
          pipelineTraces: 'Pipeline Traces',
          deploymentHistory: 'Deployment History',
        },
        gateway: {
          title: 'Gateway Adapters',
          subtitle: 'Zero-Touch GitOps monitoring — configured via Git, not UI',
          failedToLoad: 'Failed to load gateway status',
        },
      },
    },
  },
});

if (typeof window !== 'undefined') {
  // Mock window.matchMedia
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: vi.fn().mockImplementation((query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: vi.fn(),
      removeListener: vi.fn(),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      dispatchEvent: vi.fn(),
    })),
  });
}

if (typeof navigator !== 'undefined') {
  // Mock navigator.clipboard
  Object.assign(navigator, {
    clipboard: {
      writeText: vi.fn().mockResolvedValue(undefined),
      readText: vi.fn().mockResolvedValue(''),
    },
  });
}

// Mock ResizeObserver (must be a real constructor for Recharts ResponsiveContainer)
class MockResizeObserver {
  observe = vi.fn();
  unobserve = vi.fn();
  disconnect = vi.fn();
}
(globalThis as Record<string, unknown>).ResizeObserver = MockResizeObserver;

// jsdom models neither the native top layer nor inertness; browser checks remain required.
if (typeof HTMLDialogElement !== 'undefined' && !HTMLDialogElement.prototype.showModal) {
  HTMLDialogElement.prototype.showModal = function () {
    this.setAttribute('open', '');
  };
  HTMLDialogElement.prototype.close = function () {
    this.removeAttribute('open');
  };
}
