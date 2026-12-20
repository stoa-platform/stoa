// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useRevokeSubscription } from '../../hooks/useSubscriptions';
import { subscriptionsService } from '../../services/subscriptions';

vi.mock('../../contexts/EnvironmentContext', () => ({
  usePortalEnvironment: () => ({ activeEnvironment: 'dev' }),
}));

vi.mock('../../services/subscriptions', () => ({
  subscriptionsService: { revokeSubscription: vi.fn() },
}));

describe('regression/revoke-subscription-cache', () => {
  beforeEach(() => {
    vi.resetAllMocks();
    vi.mocked(subscriptionsService.revokeSubscription).mockResolvedValue(undefined);
  });

  it('invalidates the lists and revoked subscription only in the active environment', async () => {
    const client = new QueryClient();
    const list = ['dev', 'subscriptions', undefined];
    const mine = ['dev', 'subscriptions', 'my'];
    const revoked = ['dev', 'subscription', 's1'];
    const other = ['dev', 'subscription', 's2'];
    const prodList = ['prod', 'subscriptions', undefined];
    client.setQueryData(list, { subscriptions: [{ id: 's1' }] });
    client.setQueryData(mine, [{ id: 's1' }]);
    client.setQueryData(revoked, { id: 's1' });
    client.setQueryData(other, { id: 's2' });
    client.setQueryData(prodList, { subscriptions: [] });

    const { result } = renderHook(() => useRevokeSubscription(), {
      wrapper: ({ children }) => (
        <QueryClientProvider client={client}>{children}</QueryClientProvider>
      ),
    });
    await act(() => result.current.mutateAsync('s1'));

    expect(client.getQueryState(list)?.isInvalidated).toBe(true);
    expect(client.getQueryState(mine)?.isInvalidated).toBe(true);
    expect(client.getQueryState(revoked)?.isInvalidated).toBe(true);
    expect(client.getQueryState(other)?.isInvalidated).toBe(false);
    expect(client.getQueryState(prodList)?.isInvalidated).toBe(false);
  });
});
