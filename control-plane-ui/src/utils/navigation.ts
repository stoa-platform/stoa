/**
 * Navigation helpers for embedded service views (CAB-1108).
 * Converts external links into internal iframe routes with deep-link support.
 */

import { config } from '../config';

/** Build a path to the product Observability page, or Grafana expert mode with a target URL. */
export function observabilityPath(targetUrl?: string): string {
  if (!targetUrl) return '/observability';
  return `/observability/grafana?url=${encodeURIComponent(targetUrl)}`;
}

/** Build a path to the Logs iframe, optionally with a target URL. */
export function logsPath(targetUrl?: string): string {
  if (!targetUrl) return '/logs';
  return `/logs?url=${encodeURIComponent(targetUrl)}`;
}

/** Allowed hostnames for embedded iframe URLs. */
const allowedHosts = () => [
  `grafana.${config.app.baseDomain}`,
  `prometheus.${config.app.baseDomain}`,
  'localhost',
];

/** Allowed schemes for external links and absolute embed URLs (CAB-3118). */
const ALLOWED_PROTOCOLS = ['https:', 'http:'];

/** True for an absolute http(s) URL. Check stored addresses with it before linking to them. */
export function isHttpUrl(url: string | null | undefined): boolean {
  try {
    return ALLOWED_PROTOCOLS.includes(new URL(url ?? '').protocol);
  } catch {
    return false;
  }
}

/** Allowed same-origin paths for observability embeds. */
const ALLOWED_RELATIVE_PREFIXES = ['/grafana/', '/prometheus/'];

/** Synthetic base origin used to normalize relative embed URLs and dot segments (CAB-3220). */
const RELATIVE_BASE_ORIGIN = 'http://embed.invalid';

/** Validate that a URL is safe to embed in an iframe (no open redirect). */
export function isAllowedEmbedUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    if (!ALLOWED_PROTOCOLS.includes(parsed.protocol)) return false;
    return allowedHosts().some(
      (host) => parsed.hostname === host || parsed.hostname.endsWith(`.${host}`)
    );
  } catch {
    if (!url.startsWith('/') || url.startsWith('//')) return false;
    try {
      const resolved = new URL(url, RELATIVE_BASE_ORIGIN);
      if (resolved.origin !== RELATIVE_BASE_ORIGIN) return false;
      return ALLOWED_RELATIVE_PREFIXES.some((prefix) => resolved.pathname.startsWith(prefix));
    } catch {
      return false;
    }
  }
}
