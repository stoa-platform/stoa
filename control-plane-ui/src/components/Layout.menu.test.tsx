import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen, within } from '@testing-library/react';
import type { CommandItem } from '@stoa/shared/components/CommandPalette';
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

function renderAs(role: PersonaRole) {
  useAuth.mockReturnValue(createAuthMock(role));
  renderWithProviders(<Layout>content</Layout>);
  return screen.getByRole('navigation', { name: 'Main navigation' });
}

function hrefs(root: Element): string[] {
  return Array.from(root.querySelectorAll('a'), (link) => link.getAttribute('href') ?? '');
}

function paletteCommands(): CommandItem[] {
  return setItems.mock.lastCall?.[0];
}

describe('console menu', () => {
  beforeEach(() => {
    localStorage.clear();
    setItems.mockClear();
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

  it('marks the current page', () => {
    const nav = renderAs('cpi-admin');
    const current = within(nav).getByRole('link', { current: 'page' });
    expect(current).toHaveAttribute('href', '/');
  });

  it.each<[PersonaRole, number]>([
    ['cpi-admin', 29],
    ['tenant-admin', 18],
    ['devops', 17],
    ['viewer', 17],
  ])('shows %s the full menu of %i items', (role, count) => {
    const nav = renderAs(role);
    expect(hrefs(nav)).toHaveLength(count);
    expect(within(nav).getByRole('button', { name: 'Gateway' })).toHaveAttribute(
      'aria-expanded',
      'false'
    );
  });
});
