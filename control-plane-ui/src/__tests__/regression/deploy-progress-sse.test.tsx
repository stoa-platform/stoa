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

it('adds a log when deploy-progress is named in the SSE event field', () => {
  const stream = vi.spyOn(http, 'openEventStream').mockReturnValue({ close: vi.fn() });
  const client = new QueryClient();
  const { result } = renderHook(() => useDeployEvents({ tenantId: 't1' }), {
    wrapper: ({ children }) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  });
  const { onMessage } = stream.mock.calls[0][2];
  const log = {
    tenant_id: 't1',
    deployment_id: 'd1',
    seq: 1,
    level: 'info',
    step: 'sync',
    message: 'Sync started',
  };

  act(() => {
    onMessage({ event: 'deploy-progress', data: JSON.stringify(log) });
  });

  expect(result.current.deployStates.d1?.logs).toMatchObject([log]);
});
