import { config } from './config';

/**
 * Screens kept out of the public console unless VITE_ENABLE_ADVANCED_SCREENS is "true".
 * Hiding a screen is not access control: control-plane-api still enforces permissions.
 */
export const ADVANCED_SCREENS: readonly string[] = [
  // Screens that have a menu entry
  '/operations',
  '/security-posture',
  '/llm-cost',
  '/proxy-owner',
  '/federation/accounts',
  '/observability/security',
  '/audience-governance',
  '/hegemon',
  '/admin/prospects',
  '/admin/access-requests',
  '/admin/users',
  '/admin/roles',
  '/identity',
  '/admin/settings',
  // Screens that are only reachable by URL
  '/certificates',
  '/deployments',
  '/errors',
  '/gateways/modes',
  '/my-usage',
  '/chat-settings',
  '/chat-usage',
  '/business',
  '/observability/platform',
  '/observability/grafana',
  '/observability/benchmarks',
  '/logs',
  '/eu-catalog',
  '/saas-api-keys',
  '/executions',
  '/diagnostics',
  '/analytics',
];

/** True when a link target leads to a screen of this deployment. */
export function isScreenEnabled(href: string): boolean {
  return config.features?.enableAdvancedScreens || !ADVANCED_SCREENS.includes(href.split('?')[0]);
}

/** True when GrafanaEmbed shows its content to this user, instead of its "limited to operators" notice. */
export function canUseExpertMode(hasRole: (role: string) => boolean): boolean {
  return hasRole('cpi-admin') || hasRole('devops');
}
