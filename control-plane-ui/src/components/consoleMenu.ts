import type { LucideIcon } from 'lucide-react';

export interface NavItem {
  name: string;
  href: string;
  icon: LucideIcon;
  permission?: string;
  shortcut?: string[];
  badge?: string;
  exact?: boolean;
  /** Label used outside of the parent menu (promoted entry, command palette). */
  standaloneName?: string;
  children?: NavItem[];
}

interface MenuEntry {
  href: string;
  name?: string;
  standaloneName?: string;
  children?: MenuEntry[];
}

/** Public console menu: 14 menus and 7 sub-menus. Icons and permissions come from the full catalog. */
const CONSOLE_MENU: MenuEntry[] = [
  { href: '/' },
  { href: '/apis' },
  { href: '/contracts' },
  { href: '/subscriptions', children: [{ href: '/webhooks' }] },
  { href: '/consumers' },
  { href: '/applications', children: [{ href: '/credential-mappings' }] },
  { href: '/ai-tools', children: [{ href: '/skills' }] },
  { href: '/mcp-servers', children: [{ href: '/tool-permissions' }] },
  { href: '/api-deployments' },
  { href: '/promotions' },
  {
    href: '/gateways',
    name: 'nav.gateways',
    children: [
      { href: '/gateway', standaloneName: 'nav.gatewaysOverview' },
      { href: '/drift', name: 'nav.drift' },
    ],
  },
  {
    href: '/observability',
    name: 'nav.observability',
    children: [{ href: '/observability/live-calls' }],
  },
  { href: '/audit-log' },
  { href: '/tenants' },
];

/**
 * Builds the menu a role can see. When a parent is forbidden, its allowed
 * sub-menus move up one level instead of disappearing with it.
 */
export function buildConsoleMenu(
  catalog: NavItem[],
  hasPermission: (permission: string) => boolean
): NavItem[] {
  const byHref = new Map(catalog.map((item) => [item.href, item]));

  const resolve = ({ children = [], ...entry }: MenuEntry): NavItem[] => {
    const base = byHref.get(entry.href);
    if (!base) return [];
    const visibleChildren = children.flatMap(resolve);
    if (base.permission && !hasPermission(base.permission)) {
      return visibleChildren.map((child) => ({
        ...child,
        name: child.standaloneName ?? child.name,
      }));
    }
    const item: NavItem = { ...base, ...entry };
    return [visibleChildren.length > 0 ? { ...item, children: visibleChildren } : item];
  };

  return CONSOLE_MENU.flatMap(resolve);
}
