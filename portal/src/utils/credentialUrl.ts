// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/** Whether credentials may be sent to a URL: over HTTPS, or to this machine for local development. */
export function isSafeForCredentials(url: string): boolean {
  try {
    const { protocol, hostname } = new URL(url);
    if (protocol === 'https:') return true;
    return protocol === 'http:' && /^(localhost|127\.0\.0\.1|\[::1\])$/.test(hostname);
  } catch {
    return false;
  }
}

export const UNSAFE_EXPORT_MESSAGE =
  'Export is disabled: the MCP gateway URL is not HTTPS, so your credentials would travel in clear text. Contact your administrator.';
