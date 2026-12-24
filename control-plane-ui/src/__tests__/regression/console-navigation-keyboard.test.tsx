import { fireEvent, screen } from '@testing-library/react';
import { beforeEach, expect, it, vi } from 'vitest';
import { Layout } from '../../components/Layout';
import { config } from '../../config';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

const { useAuth } = vi.hoisted(() => ({ useAuth: vi.fn() }));

vi.mock('../../contexts/AuthContext', () => ({ useAuth }));
vi.mock('../../contexts/EnvironmentContext', () => ({
  useEnvironment: () => ({
    activeEnvironment: 'dev',
    activeConfig: { label: 'Development', mode: 'full', color: 'green' },
    environments: [],
    switchEnvironment: vi.fn(),
  }),
}));
vi.mock('../../services/api', () => ({
  apiService: {
    getTenants: vi.fn().mockResolvedValue([
      { id: 'acme', name: 'acme', display_name: 'Acme' },
      { id: 'beta', name: 'beta', display_name: 'Beta' },
    ]),
  },
}));
vi.mock('../../hooks/useApiConnectivity', () => ({
  useApiConnectivity: () => ({ isConnected: true, isChecking: false }),
}));
vi.mock('@stoa/shared/components/CommandPalette', () => ({
  useCommandPalette: () => ({ setOpen: vi.fn(), setItems: vi.fn() }),
}));
vi.mock('@stoa/shared/components/ThemeToggle', () => ({ ThemeToggle: () => null }));
vi.mock('@stoa/shared/contexts', () => ({
  useTheme: () => ({ resolvedTheme: 'light', toggleTheme: vi.fn() }),
}));

beforeEach(() => {
  localStorage.clear();
  config.features.enableAdvancedScreens = false;
  useAuth.mockReturnValue(createAuthMock('cpi-admin'));
});

const renderLayout = () => renderWithProviders(<Layout>page</Layout>);

it('moves focus into the mobile menu and back on Escape', () => {
  renderLayout();
  const open = screen.getByRole('button', { name: 'Open navigation' });
  expect(open).toHaveAttribute('aria-expanded', 'false');
  fireEvent.click(open);
  expect(open).toHaveAttribute('aria-expanded', 'true');
  expect(screen.getByRole('button', { name: 'Close navigation' })).toHaveFocus();
  fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
  expect(open).toHaveAttribute('aria-expanded', 'false');
  expect(open).toHaveFocus();
});

it('announces the tenant switcher and closes it on Escape', async () => {
  renderLayout();
  const switcher = await screen.findByRole('button', { description: 'Select tenant' });
  fireEvent.click(switcher);
  expect(switcher).toHaveAttribute('aria-expanded', 'true');
  const options = () => screen.queryAllByRole('button', { name: /Beta beta/ });
  await vi.waitFor(() => expect(options()).toHaveLength(1));
  fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
  expect(options()).toHaveLength(0);
  expect(switcher).toHaveFocus();
});

it('keeps the links of a collapsed section out of the tab order', () => {
  config.features.enableAdvancedScreens = true;
  renderLayout();
  const [collapsed] = screen.getAllByRole('button', { expanded: false, name: /AI/ });
  expect(collapsed.nextElementSibling).toHaveAttribute('inert');
  fireEvent.click(collapsed);
  expect(collapsed.nextElementSibling).not.toHaveAttribute('inert');
});
