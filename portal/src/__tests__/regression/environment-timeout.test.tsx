// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { type ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import { PortalEnvironmentProvider, usePortalEnvironment } from '../../contexts/EnvironmentContext';

const mockToken = (tag: string) => [tag, 'session', 'value'].join('-');

const mockUseOidcAuth = vi.fn();

vi.mock('react-oidc-context', () => ({
  useAuth: () => mockUseOidcAuth(),
}));

function createWrapper() {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });

  return function Wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={queryClient}>
        <PortalEnvironmentProvider>{children}</PortalEnvironmentProvider>
      </QueryClientProvider>
    );
  };
}

describe('regression/CAB-3155', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    localStorage.removeItem('stoa-portal-active-environment');
    mockUseOidcAuth.mockReturnValue({
      user: { access_token: mockToken('initial') },
      signinRedirect: vi.fn(),
    });
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.restoreAllMocks();
    localStorage.removeItem('stoa-portal-active-environment');
  });

  it('aborts stalled environment discovery and clears loading', async () => {
    vi.useFakeTimers();

    let capturedSignal: AbortSignal | undefined;
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          reject(new DOMException('The operation was aborted.', 'AbortError'));
        });
      });
    });

    const { result } = renderHook(() => usePortalEnvironment(), {
      wrapper: createWrapper(),
    });

    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(capturedSignal).toBeInstanceOf(AbortSignal);
    expect(capturedSignal?.aborted).toBe(false);
    expect(result.current.loading).toBe(true);
    expect(result.current.error).toBeNull();

    await act(async () => {
      await vi.advanceTimersByTimeAsync(config.api.timeout + 1);
    });

    expect(capturedSignal?.aborted).toBe(true);
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBe('Environment discovery timed out');
    expect(result.current.environments.map((env) => env.name)).toEqual(['dev', 'staging', 'prod']);
  });

  it('aborts pending environment discovery on unmount without state updates', async () => {
    vi.useFakeTimers();
    const consoleErrorSpy = vi.spyOn(console, 'error').mockImplementation(() => {});

    let capturedSignal: AbortSignal | undefined;
    vi.spyOn(globalThis, 'fetch').mockImplementation((_input, init) => {
      capturedSignal = init?.signal ?? undefined;
      return new Promise((_resolve, reject) => {
        init?.signal?.addEventListener('abort', () => {
          reject(new DOMException('The operation was aborted.', 'AbortError'));
        });
      });
    });

    let renderCount = 0;
    const { result, unmount } = renderHook(
      () => {
        renderCount += 1;
        return usePortalEnvironment();
      },
      { wrapper: createWrapper() }
    );

    expect(capturedSignal).toBeInstanceOf(AbortSignal);
    expect(capturedSignal?.aborted).toBe(false);
    expect(result.current.loading).toBe(true);

    const rendersBeforeUnmount = renderCount;
    unmount();

    expect(capturedSignal?.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(config.api.timeout + 1);
    });

    expect(renderCount).toBe(rendersBeforeUnmount);
    expect(result.current.loading).toBe(true);
    expect(result.current.error).toBeNull();
    expect(consoleErrorSpy).not.toHaveBeenCalled();
  });

  it('aborts superseded request and ignores stale results when token changes', async () => {
    vi.useFakeTimers();

    const signals: Array<AbortSignal | undefined> = [];
    let resolveFirst!: (value: Response) => void;

    vi.spyOn(globalThis, 'fetch')
      .mockImplementationOnce((_input, init) => {
        signals.push(init?.signal ?? undefined);
        return new Promise<Response>((resolve) => {
          resolveFirst = resolve;
        });
      })
      .mockImplementationOnce((_input, init) => {
        signals.push(init?.signal ?? undefined);
        return Promise.resolve(
          new Response(
            JSON.stringify({
              environments: [
                {
                  name: 'staging',
                  label: 'Staging',
                  mode: 'full',
                  color: 'amber',
                  endpoints: null,
                  is_current: true,
                },
              ],
            }),
            { status: 200, headers: { 'Content-Type': 'application/json' } }
          )
        );
      });

    const { result, rerender } = renderHook(() => usePortalEnvironment(), {
      wrapper: createWrapper(),
    });

    expect(signals).toHaveLength(1);
    expect(signals[0]?.aborted).toBe(false);

    mockUseOidcAuth.mockReturnValue({
      user: { access_token: mockToken('refreshed') },
      signinRedirect: vi.fn(),
    });

    await act(async () => {
      rerender();
      await Promise.resolve();
    });

    expect(signals).toHaveLength(2);
    expect(signals[0]?.aborted).toBe(true);
    expect(signals[1]?.aborted).toBe(false);
    expect(result.current.loading).toBe(false);
    expect(result.current.error).toBeNull();
    expect(result.current.environments.map((env) => env.name)).toEqual(['staging']);

    // Resolving the superseded request must not overwrite newer state.
    await act(async () => {
      resolveFirst(
        new Response(
          JSON.stringify({
            environments: [
              {
                name: 'dev',
                label: 'Stale Dev',
                mode: 'full',
                color: 'green',
                endpoints: null,
                is_current: true,
              },
            ],
          }),
          { status: 200, headers: { 'Content-Type': 'application/json' } }
        )
      );
      await Promise.resolve();
    });

    expect(result.current.environments.map((env) => env.name)).toEqual(['staging']);
    expect(result.current.error).toBeNull();
  });
});
