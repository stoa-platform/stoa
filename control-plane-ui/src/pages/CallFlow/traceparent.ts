// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

function generateSpanId(): string {
  const bytes = new Uint8Array(8);
  do {
    crypto.getRandomValues(bytes);
  } while (bytes.every((byte) => byte === 0));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('');
}

export function buildTraceparent(traceId: string, spanId?: string): string | null {
  if (!/^[0-9a-f]{32}$/i.test(traceId) || /^0+$/.test(traceId)) return null;

  const parentId =
    spanId && /^[0-9a-f]{16}$/i.test(spanId) && !/^0+$/.test(spanId)
      ? spanId.toLowerCase()
      : generateSpanId();
  return `00-${traceId.toLowerCase()}-${parentId}-01`;
}
