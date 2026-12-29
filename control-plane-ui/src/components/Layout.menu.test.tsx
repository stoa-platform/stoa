import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import type { CommandItem } from '@stoa/shared/components/CommandPalette';
import { config } from '../config';
import { createAuthMock, renderWithProviders, type PersonaRole } from '../test/helpers';
import { Layout } from './Layout';

const { useAuth, setItems } = vi.hoisted(() => ({ useAuth: vi.fn(), setItems: vi.fn() }));

vi.mock('../contexts/AuthContext', () => ({ useAuth }));
vi.mock('../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({
    activeEnvironment: 'dev',
    activeConfig: { label: 'Development', mode: 'full', color: 'green' },
    environments: [],
    switchEnvironment: vi.fn(),
  }),
}));
vi.mock('../services/api', () => ({ apiService: { getTenants: vi.fn().mockResolvedValue([]) } }));
vi.mock('../hooks/useApiConnectivity', () => ({
  useApiConnectivity: () => ({ isConnected: true, isChecking: false }),
}));
vi.mock('@stoa/shared/components/CommandPalette', () => ({
  useCommandPalette: () => ({ setOpen: vi.fn(), setItems }),
}));
vi.mock('@stoa/shared/components/ThemeToggle', () => ({ ThemeToggle: () => null }));
vi.mock('@stoa/shared/contexts', () => ({
  useTheme: () => ({ resolvedTheme: 'light', toggleTheme: vi.fn() }),
}));

type Menu = [href: string, ...children: string[]][];

const CPI_ADMIN: Menu = [
  ['/'],
  ['/apis'],
  ['/contracts'],
  ['/subscriptions', '/webhooks'],
  ['/consumers'],
  ['/applications', '/credential-mappings'],
  ['/ai-tools', '/skills'],
  ['/mcp-servers', '/tool-permissions'],
  ['/api-deployments'],
  ['/promotions'],
  ['/gateways', '/gateway', '/drift'],
  ['/observability', '/observability/live-calls'],
  ['/audit-log'],
  ['/tenants'],
];

const TENANT_ADMIN: Menu = CPI_ADMIN.filter(
  ([href]) => !['/promotions', '/tenants'].includes(href)
).map((entry) => (entry[0] === '/gateways' ? ['/gateway'] : entry));

// Without admin:servers, tool permissions move up as well
const READER: Menu = TENANT_ADMIN.map((entry) =>
  entry[0] === '/mcp-servers' ? ['/tool-permissions'] : entry
);

const PROMOTABLE = ['/gateway', '/tool-permissions'];

function renderAs(role: PersonaRole) {
  useAuth.mockReturnValue(createAuthMock(role));
  renderWithProviders(<Layout>content</Layout>);
  return screen.getByRole('navigation', { name: 'Main navigation' });
}

function hrefs(root: Element): string[] {
  return Array.from(root.querySelectorAll('a'), (link) => link.getAttribute('href') ?? '');
}

function readMenu(nav: HTMLElement): string[][] {
  const topLevel = Array.from(nav.querySelectorAll('li')).filter(
    (item) => !item.parentElement?.closest('li')
  );
  return topLevel.map(hrefs);
}

function paletteCommands(): CommandItem[] {
  return setItems.mock.lastCall?.[0];
}

describe('console menu', () => {
  beforeEach(() => {
    localStorage.clear();
    setItems.mockClear();
    config.features.enableAdvancedScreens = false;
  });

  it.each<[PersonaRole, Menu, number, number]>([
    ['cpi-admin', CPI_ADMIN, 14, 7],
    ['tenant-admin', TENANT_ADMIN, 11, 6],
    ['devops', READER, 10, 6],
    ['viewer', READER, 10, 6],
  ])('shows %s its exact menus and sub-menus', (role, expected, menus, subMenus) => {
    const nav = renderAs(role);
    expect(readMenu(nav)).toEqual(expected);

    // Promoted entries still count as sub-menus, wherever they are displayed
    const promoted = expected.filter(([href]) => PROMOTABLE.includes(href)).length;
    const nested = expected.reduce((total, [, ...children]) => total + children.length, 0);
    expect([expected.length - promoted, nested + promoted]).toEqual([menus, subMenus]);
  });

  it.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    'offers %s the same screens in the command palette',
    (role) => {
      const nav = renderAs(role);
      const targets = paletteCommands()
        .filter((command) => command.id.startsWith('nav-'))
        .map((command) => command.id.replace('nav-', ''));
      expect(targets).toEqual(hrefs(nav));
    }
  );

  it.each<[PersonaRole, string[]]>([
    ['cpi-admin', ['action-new-api', 'action-new-tenant']],
    ['tenant-admin', ['action-new-api']],
    ['devops', ['action-new-api']],
    ['viewer', []],
  ])('only offers %s the palette actions it may run', (role, expected) => {
    renderAs(role);
    const actions = paletteCommands().filter((command) => command.section === 'Actions');
    expect(actions.map((command) => command.id)).toEqual(expected);
  });

  it.each<[string, Partial<ReturnType<typeof createAuthMock>>]>([
    ['nobody is signed in', { user: null as never }],
    ['the role is unknown', { hasRole: () => false }],
  ])('only shows the screens without a permission when %s', (_case, override) => {
    useAuth.mockReturnValue({
      ...createAuthMock('viewer'),
      hasPermission: () => false,
      ...override,
    });
    renderWithProviders(<Layout>content</Layout>);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(readMenu(nav)).toEqual([['/'], ['/observability', '/observability/live-calls']]);
    expect(paletteCommands().filter((command) => command.section === 'Actions')).toEqual([]);
  });

  it('removes menus and palette commands when permissions are withdrawn', () => {
    useAuth.mockReturnValue(createAuthMock('cpi-admin'));
    const { rerender } = renderWithProviders(<Layout>content</Layout>);
    const nav = screen.getByRole('navigation', { name: 'Main navigation' });
    expect(readMenu(nav)).toEqual(CPI_ADMIN);

    useAuth.mockReturnValue(createAuthMock('viewer'));
    rerender(<Layout>content</Layout>);
    expect(readMenu(nav)).toEqual(READER);
    const commands = paletteCommands().map((command) => command.id);
    expect(commands).not.toContain('nav-/tenants');
    expect(commands).not.toContain('action-new-tenant');
  });

  it('names a promoted sub-menu so that it makes sense without its parent', () => {
    const nav = renderAs('viewer');
    expect(within(nav).getByRole('link', { name: 'Gateway overview' })).toBeInTheDocument();
    expect(within(nav).queryByRole('link', { name: 'Overview' })).not.toBeInTheDocument();
  });

  it('keeps the short sub-menu name under its parent and marks the current page', () => {
    const nav = renderAs('cpi-admin');
    expect(within(nav).getByRole('link', { name: 'Overview' })).toHaveAttribute('href', '/gateway');
    expect(nav.querySelectorAll('[aria-current="page"]')).toHaveLength(1);
  });

  it.each<[PersonaRole, number]>([
    ['cpi-admin', 29],
    ['tenant-admin', 18],
    ['devops', 17],
    ['viewer', 17],
  ])('shows %s the full menu of %i items when advanced screens are on', (role, count) => {
    config.features.enableAdvancedScreens = true;
    const nav = renderAs(role);
    expect(hrefs(nav)).toHaveLength(count);
    expect(within(nav).getByRole('button', { name: 'Gateway' })).toHaveAttribute(
      'aria-expanded',
      'false'
    );
  });
});
