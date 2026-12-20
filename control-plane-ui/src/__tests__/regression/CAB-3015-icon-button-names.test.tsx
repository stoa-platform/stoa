// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, screen } from '@testing-library/react';
import i18n from 'i18next';
import { CommandPaletteProvider } from '@stoa/shared/components/CommandPalette';
import { ThemeProvider } from '@stoa/shared/contexts';
import { Layout } from '../../components/Layout';
import * as auth from '../../contexts/AuthContext';
import { EnvironmentProvider } from '../../contexts/EnvironmentContext';
import { createAuthMock, type PersonaRole, renderWithProviders } from '../../test/helpers';

vi.mock('react-oidc-context', () => ({ useAuth: () => ({ user: null }) }));
vi.mock('../../services/api', () => ({ apiService: { getTenants: async () => [] } }));
vi.mock('../../hooks/useApiConnectivity', () => ({
  useApiConnectivity: () => ({ isConnected: true, isChecking: false }),
}));

function getIconButton(name: string) {
  const button = screen.getByRole('button', { name });
  expect(button).toHaveAttribute('type', 'button');
  expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
  return button;
}

describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
  'regression/CAB-3015 mobile layout for %s',
  (role) => {
    beforeEach(() => {
      vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
      renderWithProviders(
        <ThemeProvider>
          <EnvironmentProvider>
            <CommandPaletteProvider>
              <Layout>Page content</Layout>
            </CommandPaletteProvider>
          </EnvironmentProvider>
        </ThemeProvider>
      );
    });

    afterEach(() => {
      vi.restoreAllMocks();
    });

    it('opens and closes the sidebar using named navigation buttons', () => {
      const open = getIconButton('Open navigation');
      const sidebar = screen.getByRole('heading', { name: 'STOA' }).closest('.fixed');
      expect(sidebar).toHaveClass('-translate-x-full');
      fireEvent.click(open);
      expect(sidebar).toHaveClass('translate-x-0');
      fireEvent.click(getIconButton('Close navigation'));
      expect(sidebar).toHaveClass('-translate-x-full');
    });

    it('opens the command palette using the translated search button', () => {
      const search = getIconButton(i18n.t('common.search'));
      expect(screen.queryByRole('dialog', { name: 'Search commands' })).not.toBeInTheDocument();
      // jsdom does not implement scrolling to the selected command.
      const scrollIntoView = HTMLElement.prototype.scrollIntoView;
      HTMLElement.prototype.scrollIntoView = vi.fn();
      try {
        fireEvent.click(search);
        expect(screen.getByRole('dialog', { name: 'Search commands' })).toBeVisible();
      } finally {
        HTMLElement.prototype.scrollIntoView = scrollIntoView;
      }
    });
  }
);
