// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, renderHook } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { useDeployEvents } from '../../hooks/useDeployEvents';
import * as http from '../../services/http';

afterEach(() => {
  vi.restoreAllMocks();
});

it('preserves an explicit zero sequence after a deployment log with sequence one', () => {
  const stream = vi.spyOn(http, 'openEventStream').mockReturnValue({ close: vi.fn() });
  const client = new QueryClient();
  const { result } = renderHook(() => useDeployEvents({ tenantId: 't1' }), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  const { onMessage } = stream.mock.calls[0][2];

  act(() => {
    for (const seq of [1, 0]) {
      onMessage({
        event: 'deploy-progress',
        data: JSON.stringify({ tenant_id: 't1', deployment_id: 'd1', seq }),
      });
    }
  });

  expect(result.current.deployStates.d1.logs.map((log) => log.seq)).toEqual([1, 0]);
});
