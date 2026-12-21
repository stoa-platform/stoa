// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { useChatService } from '../useChatService';

async function readDeltas(...chunks: string[]) {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder();
      for (const chunk of chunks) controller.enqueue(encoder.encode(chunk));
      controller.close();
    },
  });
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(body)));

  const { result } = renderHook(() =>
    useChatService({
      apiBaseUrl: 'https://api.test',
      getToken: () => 'test-token',
      getTenantId: () => 'test-tenant',
      createConversation: async () => ({ id: 'test-conversation' }),
    })
  );
  const deltas: string[] = [];
  await act(() => result.current.sendMessageStream('hello', { onDelta: (d) => deltas.push(d) }));
  return deltas;
}

describe('regression/CAB-3206', () => {
  const frame = 'data: {"delta":"OK"}\r\n\r\n';
  const splits = Array.from({ length: frame.length + 1 }, (_, i) => i);

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each(splits)('emits OK exactly once when split at byte %i', async (i) => {
    expect(await readDeltas(frame.slice(0, i), frame.slice(i))).toEqual(['OK']);
  });

  it('emits successive events in order across split CRLF pairs', async () => {
    const deltas = await readDeltas(
      'data: {"delta":"A"}\r\n\r',
      '\ndata: {"delta":"B"}\r\n\r',
      '\n'
    );
    expect(deltas).toEqual(['A', 'B']);
  });

  it('accepts an LF-only frame', async () => {
    expect(await readDeltas('data: {"delta":"OK"}\n\n')).toEqual(['OK']);
  });

  it('accepts a whole CRLF frame', async () => {
    expect(await readDeltas(frame)).toEqual(['OK']);
  });
});
