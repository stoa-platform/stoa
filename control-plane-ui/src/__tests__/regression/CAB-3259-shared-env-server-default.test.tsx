import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { renderHook, waitFor } from '@testing-library/react';
import {
  EnvironmentProvider,
  useEnvironment,
  type EnvironmentListResponse,
} from '@stoa/shared/contexts/EnvironmentContext';

const STORAGE_KEY = 'stoa-environment';

const mockResponse: EnvironmentListResponse = {
  environments: [
    {
      name: 'production',
      label: 'Production',
      mode: 'read-only',
      color: '#ef4444',
      endpoints: {
        api_url: 'https://api.gostoa.dev',
        keycloak_url: 'https://auth.gostoa.dev',
        keycloak_realm: 'stoa',
        mcp_url: 'https://mcp.gostoa.dev',
      },
      is_current: false,
    },
    {
      name: 'dev',
      label: 'Development',
      mode: 'full',
      color: '#22c55e',
      endpoints: {
        api_url: 'https://api.dev.gostoa.dev',
        keycloak_url: 'https://auth.dev.gostoa.dev',
        keycloak_realm: 'stoa',
        mcp_url: 'https://mcp.dev.gostoa.dev',
      },
      is_current: true,
    },
  ],
  current: 'dev',
};

const getAccessToken = async () => 'test-token';

function createWrapper() {
  return function Wrapper({ children }: { children: React.ReactNode }) {
    return (
      <EnvironmentProvider apiBaseUrl="https://api.test.dev" getAccessToken={getAccessToken}>
        {children}
      </EnvironmentProvider>
    );
  };
}

describe('regression/CAB-3259', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.clear();
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => mockResponse,
      })
    );
  });

  afterEach(() => {
    localStorage.clear();
    vi.unstubAllGlobals();
  });

  it('falls back to server default when localStorage holds a removed environment', async () => {
    localStorage.setItem(STORAGE_KEY, 'removed-env');

    const { result } = renderHook(() => useEnvironment(), {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.currentName).toBe('dev');
    expect(result.current.current?.name).toBe('dev');
  });

  it('preserves stored environment when it still exists in server list', async () => {
    localStorage.setItem(STORAGE_KEY, 'production');

    const { result } = renderHook(() => useEnvironment(), {
      wrapper: createWrapper(),
    });

    await waitFor(() => {
      expect(result.current.loading).toBe(false);
    });

    expect(result.current.currentName).toBe('production');
    expect(result.current.current?.name).toBe('production');
  });
});
