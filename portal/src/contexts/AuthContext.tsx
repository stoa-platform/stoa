/**
 * STOA Developer Portal - Authentication Context with RBAC
 *
 * Provides authentication state and RBAC helpers (hasPermission, hasRole, hasScope).
 * Fetches permissions from /v1/me endpoint (single source of truth).
 */
import {
  createContext,
  useContext,
  useEffect,
  useState,
  useCallback,
  useRef,
  ReactNode,
} from 'react';
import { useAuth as useOidcAuth, hasAuthParams } from 'react-oidc-context';
import type { User, UserPermissionsResponse } from '../types';
import { apiClient, setAccessToken } from '../services/api';
import { config } from '../config';
import { decodeJwtPayload } from '../utils/jwt';

interface AuthContextType {
  user: User | null;
  isAuthenticated: boolean;
  isLoading: boolean;
  isReady: boolean; // True when permissions are loaded
  accessToken: string | null;

  // RBAC helpers
  hasPermission: (permission: string) => boolean;
  hasAnyPermission: (permissions: string[]) => boolean;
  hasAllPermissions: (permissions: string[]) => boolean;
  hasRole: (role: string) => boolean;
  hasScope: (scope: string) => boolean;

  // Actions
  login: () => void;
  logout: () => void;
  register: () => void;
  refreshPermissions: () => Promise<void>;
}

const AuthContext = createContext<AuthContextType | undefined>(undefined);

// Role to permissions mapping (fallback if /v1/me fails)
const ROLE_PERMISSIONS: Record<string, string[]> = {
  'cpi-admin': [
    'tenants:create',
    'tenants:read',
    'tenants:update',
    'tenants:delete',
    'apis:create',
    'apis:read',
    'apis:update',
    'apis:delete',
    'apis:deploy',
    'apis:promote',
    'apps:create',
    'apps:read',
    'apps:update',
    'apps:delete',
    'users:manage',
    'audit:read',
  ],
  'tenant-admin': [
    'tenants:read',
    'apis:create',
    'apis:read',
    'apis:update',
    'apis:delete',
    'apis:deploy',
    'apis:promote',
    'apps:create',
    'apps:read',
    'apps:update',
    'apps:delete',
    'users:manage',
    'audit:read',
  ],
  devops: [
    'tenants:read',
    'apis:create',
    'apis:read',
    'apis:update',
    'apis:deploy',
    'apis:promote',
    'apps:create',
    'apps:read',
    'apps:update',
    'audit:read',
  ],
  viewer: ['tenants:read', 'apis:read', 'apps:read', 'audit:read'],
};

// Role to scopes mapping (fallback if /v1/me fails)
const ROLE_SCOPES: Record<string, string[]> = {
  'cpi-admin': [
    'stoa:platform:read',
    'stoa:platform:write',
    'stoa:catalog:read',
    'stoa:catalog:write',
    'stoa:subscriptions:read',
    'stoa:subscriptions:write',
    'stoa:metrics:read',
    'stoa:logs:full',
    'stoa:security:read',
    'stoa:security:write',
    'stoa:tools:read',
    'stoa:tools:execute',
  ],
  'tenant-admin': [
    'stoa:catalog:read',
    'stoa:catalog:write',
    'stoa:subscriptions:read',
    'stoa:subscriptions:write',
    'stoa:metrics:read',
    'stoa:logs:functional',
    'stoa:tools:read',
    'stoa:tools:execute',
  ],
  devops: [
    'stoa:catalog:read',
    'stoa:catalog:write',
    'stoa:subscriptions:read',
    'stoa:metrics:read',
    'stoa:logs:technical',
    'stoa:tools:read',
    'stoa:tools:execute',
  ],
  viewer: ['stoa:catalog:read', 'stoa:subscriptions:read', 'stoa:metrics:read', 'stoa:tools:read'],
};

function derivePermissionsFromRoles(roles: string[]): string[] {
  const perms = new Set<string>();
  roles.forEach((role) => {
    ROLE_PERMISSIONS[role]?.forEach((p) => perms.add(p));
  });
  return Array.from(perms).sort();
}

function deriveScopesFromRoles(roles: string[]): string[] {
  const scopes = new Set<string>();
  roles.forEach((role) => {
    ROLE_SCOPES[role]?.forEach((s) => scopes.add(s));
  });
  return Array.from(scopes).sort();
}

function getHttpStatus(error: unknown): number | undefined {
  if (typeof error !== 'object' || error === null) return undefined;
  const responseStatus = (error as { response?: { status?: unknown } }).response?.status;
  if (typeof responseStatus === 'number') return responseStatus;
  const status = (error as { status?: unknown }).status;
  return typeof status === 'number' ? status : undefined;
}

/** Keeps the strings of a list received from outside. Anything else gives no right. */
function asStrings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item) => typeof item === 'string') : [];
}

function filterSystemRoles(roles: string[]): string[] {
  return roles.filter(
    (r) => !r.startsWith('default-roles-') && r !== 'offline_access' && r !== 'uma_authorization'
  );
}

interface TokenClaims {
  tenant_id?: string;
  tenantId?: string;
  'tenant-id'?: string;
  organization?: string;
  org?: string;
  realm_access?: { roles?: unknown };
  resource_access?: Record<string, { tenant_id?: string } | undefined>;
}

function extractUserFromToken(oidcUser: {
  profile?: Record<string, unknown>;
  access_token?: string;
}): Partial<User> | null {
  if (!oidcUser?.profile) return null;

  const profile = oidcUser.profile;

  // Extract tenant_id and organization from token if available
  let tenantId: string | undefined;
  let organization: string | undefined;
  let roles: string[] = [];

  if (oidcUser.access_token) {
    const payload = decodeJwtPayload(oidcUser.access_token) as TokenClaims | null;
    if (payload) {
      // Try multiple possible claim locations for tenant_id
      tenantId =
        payload.tenant_id ||
        payload.tenantId ||
        payload['tenant-id'] ||
        payload.resource_access?.['control-plane-api']?.tenant_id;
      organization = payload.organization || payload.org;

      // Extract roles from realm_access
      roles = filterSystemRoles(asStrings(payload.realm_access?.roles));
    } else {
      console.warn('[AuthContext] Failed to decode access_token');
    }
  }

  // Self-registered users have no STOA role — default to viewer (read-only portal access)
  const knownRoles = Object.keys(ROLE_PERMISSIONS);
  if (roles.length === 0 || !roles.some((r) => knownRoles.includes(r))) {
    roles = ['viewer'];
  }

  const isCpiAdmin = roles.includes('cpi-admin');

  return {
    id: profile.sub as string | undefined,
    email: (profile.email as string) || '',
    name: (profile.name as string) || (profile.preferred_username as string) || '',
    tenant_id: tenantId || (profile.tenant_id as string | undefined),
    organization: organization || (profile.organization as string | undefined),
    roles,
    permissions: [], // Will be populated from /v1/me or fallback
    effective_scopes: [], // Will be populated from /v1/me or fallback
    is_admin: isCpiAdmin,
  };
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const oidc = useOidcAuth();
  const [user, setUser] = useState<User | null>(null);
  const [isReady, setIsReady] = useState(false);
  const provisioningRef = useRef(false);
  const fetchingRef = useRef(false);
  const lastTokenRef = useRef<string | null>(null);

  // Auto-provision personal tenant for users without one
  const provisionPersonalTenant = useCallback(async () => {
    if (provisioningRef.current) return;
    provisioningRef.current = true;
    try {
      const response = await apiClient.post<{ tenant_id: string }>('/v1/me/tenant');
      // Set tenant_id immediately from API response (don't wait for token refresh)
      const tenantId = response.data.tenant_id;
      if (tenantId) {
        setUser((prev) => (prev ? { ...prev, tenant_id: tenantId } : null));
      }
      // Refresh token in background to get tenant_id in JWT for future sessions
      oidc.signinSilent().catch(() => {
        console.warn('[AuthContext] Silent refresh after provisioning failed');
      });
    } catch (error) {
      const status = getHttpStatus(error);
      if (status !== undefined) {
        console.error('[AuthContext] Tenant provisioning failed', status);
      } else {
        console.error('[AuthContext] Tenant provisioning failed');
      }
      provisioningRef.current = false;
    }
  }, [oidc]);

  // Fetch permissions from backend (single source of truth)
  // Uses fetchingRef to prevent concurrent/repeated calls (e.g., when oidc object
  // is recreated every render by react-oidc-context)
  const fetchUserPermissions = useCallback(async (): Promise<void> => {
    if (!oidc.user?.access_token) {
      console.warn('[AuthContext] No access token available for /v1/me');
      return;
    }

    // Prevent concurrent fetches — react-oidc-context recreates oidc object every
    // render, which can cause cascading re-renders and repeated calls
    if (fetchingRef.current) return;
    fetchingRef.current = true;

    try {
      const response = await apiClient.get<UserPermissionsResponse>('/v1/me');
      const data = response.data;

      setUser((prev) =>
        prev
          ? {
              ...prev,
              roles: asStrings(data.roles),
              permissions: asStrings(data.permissions),
              effective_scopes: asStrings(data.effective_scopes),
              role_display_names: data.role_display_names,
              tenant_id: data.tenant_id || prev.tenant_id,
            }
          : null
      );
    } catch (error) {
      const status = getHttpStatus(error);
      if (status !== undefined) {
        console.warn('[AuthContext] Failed to fetch /v1/me, using fallback', status);
      } else {
        console.warn('[AuthContext] Failed to fetch /v1/me, using fallback');
      }
      // Fallback: derive permissions from roles locally
      setUser((prev) => {
        if (!prev) return null;
        return {
          ...prev,
          permissions: derivePermissionsFromRoles(prev.roles),
          effective_scopes: deriveScopesFromRoles(prev.roles),
        };
      });
    } finally {
      fetchingRef.current = false;
      setIsReady(true);
    }
  }, [oidc.user?.access_token]);

  // Handle OIDC user changes — keyed on access_token string (stable primitive).
  // react-oidc-context recreates the oidc object on every render, so using
  // oidc.user (object ref) as a dep would fire this effect on every render,
  // causing an infinite fetchUserPermissions loop.
  const accessToken = oidc.user?.access_token || null;
  useEffect(() => {
    // Only re-process when the token actually changes (new login or token refresh)
    if (accessToken === lastTokenRef.current) return;
    lastTokenRef.current = accessToken;

    if (oidc.user && accessToken) {
      const extractedUser = extractUserFromToken(oidc.user);
      if (extractedUser) {
        // Use functional update to preserve tenant_id from provisioning
        // (token may not yet contain the tenant_id claim after KC group assignment)
        setUser((prev) => ({
          id: extractedUser.id!,
          email: extractedUser.email!,
          name: extractedUser.name!,
          tenant_id: extractedUser.tenant_id || prev?.tenant_id,
          organization: extractedUser.organization,
          roles: extractedUser.roles || [],
          permissions: derivePermissionsFromRoles(extractedUser.roles || []),
          effective_scopes: deriveScopesFromRoles(extractedUser.roles || []),
          is_admin: extractedUser.is_admin,
        }));
        setAccessToken(accessToken);

        // Fetch full permissions from backend (once per token)
        fetchUserPermissions();
      }
    } else {
      setUser(null);
      setAccessToken(null);
      setIsReady(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- accessToken is the stable trigger; oidc.user is read inside but not a dep (recreated every render)
  }, [accessToken]);

  // Auto-provision personal tenant for self-registered users without one
  useEffect(() => {
    if (isReady && user && !user.tenant_id && !provisioningRef.current) {
      provisionPersonalTenant();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- narrow deps: only trigger on tenant_id presence
  }, [isReady, user?.tenant_id]);

  // Auto-login if we have auth params in URL (callback from Keycloak)
  useEffect(() => {
    if (!oidc.isAuthenticated && !oidc.isLoading && hasAuthParams()) {
      oidc.signinRedirect();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- oidc object recreated every render
  }, [oidc.isAuthenticated, oidc.isLoading]);

  // RBAC Helpers
  const hasPermission = useCallback(
    (permission: string): boolean => {
      if (!user) return false;
      return user.permissions.includes(permission);
    },
    [user]
  );

  const hasAnyPermission = useCallback(
    (permissions: string[]): boolean => {
      if (!user) return false;
      return permissions.some((p) => user.permissions.includes(p));
    },
    [user]
  );

  const hasAllPermissions = useCallback(
    (permissions: string[]): boolean => {
      if (!user) return false;
      return permissions.every((p) => user.permissions.includes(p));
    },
    [user]
  );

  const hasRole = useCallback(
    (role: string): boolean => {
      if (!user) return false;
      return user.roles.includes(role);
    },
    [user]
  );

  const hasScope = useCallback(
    (scope: string): boolean => {
      if (!user) return false;
      return user.effective_scopes.includes(scope);
    },
    [user]
  );

  const register = useCallback(() => {
    const { keycloak } = config;
    const registrationUrl =
      `${keycloak.authority}/protocol/openid-connect/registrations` +
      `?client_id=${encodeURIComponent(keycloak.clientId)}` +
      `&response_type=code` +
      `&redirect_uri=${encodeURIComponent(window.location.origin)}` +
      `&scope=openid`;
    window.location.href = registrationUrl;
  }, []);

  const value: AuthContextType = {
    user,
    isAuthenticated: oidc.isAuthenticated,
    isLoading: oidc.isLoading,
    isReady,
    accessToken: oidc.user?.access_token || null,

    // RBAC helpers
    hasPermission,
    hasAnyPermission,
    hasAllPermissions,
    hasRole,
    hasScope,

    // Actions
    login: () => oidc.signinRedirect(),
    logout: () => oidc.signoutRedirect(),
    register,
    refreshPermissions: fetchUserPermissions,
  };

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (context === undefined) {
    throw new Error('useAuth must be used within an AuthProvider');
  }
  return context;
}

// Convenience hooks for specific checks
export function usePermission(permission: string): boolean {
  const { hasPermission } = useAuth();
  return hasPermission(permission);
}

export function useRole(role: string): boolean {
  const { hasRole } = useAuth();
  return hasRole(role);
}

export function useScope(scope: string): boolean {
  const { hasScope } = useAuth();
  return hasScope(scope);
}
