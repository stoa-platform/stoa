/**
 * Navigation helpers for embedded service views (CAB-1108).
 * Converts external links into internal iframe routes with deep-link support.
 */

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
const ALLOWED_HOSTS = ['grafana.gostoa.dev', 'prometheus.gostoa.dev', 'localhost'];

/** Allowed schemes for absolute embed URLs (CAB-3118). */
const ALLOWED_PROTOCOLS = ['https:', 'http:'];

/** Allowed same-origin paths for observability embeds. */
const ALLOWED_RELATIVE_PREFIXES = ['/grafana/', '/prometheus/'];

/** Validate that a URL is safe to embed in an iframe (no open redirect). */
export function isAllowedEmbedUrl(url: string): boolean {
  try {
    const parsed = new URL(url);
    if (!ALLOWED_PROTOCOLS.includes(parsed.protocol)) return false;
    return ALLOWED_HOSTS.some(
      (host) => parsed.hostname === host || parsed.hostname.endsWith(`.${host}`)
    );
  } catch {
    return ALLOWED_RELATIVE_PREFIXES.some((prefix) => url.startsWith(prefix));
  }
}
