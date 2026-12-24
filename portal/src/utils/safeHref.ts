// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/** A link received from an API: kept only when it is http(s) or a path of this site. */
export function safeHref(url?: string | null): string | undefined {
  if (!url) return undefined;
  if (/^\/(?![/\\])/.test(url)) return url;
  try {
    return /^https?:$/.test(new URL(url).protocol) ? url : undefined;
  } catch {
    return undefined;
  }
}
