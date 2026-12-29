/**
 * SubNav component tests (CAB-1785)
 */

import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { config } from '../config';
import { useAuth } from '../contexts/AuthContext';
import { createAuthMock } from '../test/helpers';
import { SubNav } from './SubNav';
import {
  apiCatalogTabs,
  consumersTabs,
  applicationsTabs,
  gatewayTabs,
  observabilityTabs,
} from './subNavGroups';

vi.mock('../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

function renderSubNav(tabs: typeof apiCatalogTabs, initialPath = '/') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <SubNav tabs={tabs} />
    </MemoryRouter>
  );
}

describe('SubNav', () => {
  beforeEach(() => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
  });

  it('renders all tabs with labels', () => {
    renderSubNav(apiCatalogTabs);
    expect(screen.getByText('APIs')).toBeInTheDocument();
    expect(screen.getByText('Subscriptions')).toBeInTheDocument();
    expect(screen.getByText('Contracts')).toBeInTheDocument();
  });

  it('renders tabs as links with correct hrefs', () => {
    renderSubNav(apiCatalogTabs);
    const apisLink = screen.getByText('APIs').closest('a');
    expect(apisLink).toHaveAttribute('href', '/apis');
    const subscriptionsLink = screen.getByText('Subscriptions').closest('a');
    expect(subscriptionsLink).toHaveAttribute('href', '/subscriptions');
  });

  it('marks the active tab based on current path', () => {
    renderSubNav(apiCatalogTabs, '/subscriptions');
    const activeLink = screen.getByText('Subscriptions').closest('a');
    expect(activeLink).toHaveAttribute('aria-current', 'page');
    // Other tabs should not have aria-current
    const apisLink = screen.getByText('APIs').closest('a');
    expect(apisLink).not.toHaveAttribute('aria-current');
  });

  it('applies active styles to current tab', () => {
    renderSubNav(apiCatalogTabs, '/apis');
    const activeLink = screen.getByText('APIs').closest('a');
    expect(activeLink?.className).toContain('border-primary-600');
    const inactiveLink = screen.getByText('Contracts').closest('a');
    expect(inactiveLink?.className).toContain('border-transparent');
  });

  it('renders the nav element with accessible label', () => {
    renderSubNav(apiCatalogTabs);
    const nav = screen.getByRole('navigation', { name: 'Sub-navigation' });
    expect(nav).toBeInTheDocument();
  });

  describe('tabs of advanced screens', () => {
    const initial = config.features.enableAdvancedScreens;
    afterEach(() => {
      config.features.enableAdvancedScreens = initial;
    });

    const groups = {
      consumers: {
        tabs: consumersTabs,
        available: { Consumers: '/consumers', 'Credential Mappings': '/credential-mappings' },
        advanced: { Certificates: '/certificates' },
      },
      applications: {
        tabs: applicationsTabs,
        available: { Applications: '/applications', Webhooks: '/webhooks' },
        advanced: { 'Security Profiles': '/security-posture' },
      },
      observability: {
        tabs: observabilityTabs,
        available: {
          'Gateway Health': '/observability',
          'Live Calls': '/observability/live-calls',
        },
        advanced: {
          'Security & Guardrails': '/observability/security',
          'Expert Mode': '/observability/grafana',
        },
      },
    };

    it.each(
      Object.entries(groups).flatMap(([name, group]) =>
        [false, true].map((enabled) => ({ name, enabled, ...group }))
      )
    )('$name, enabled: $enabled', ({ tabs, available, advanced, enabled }) => {
      config.features.enableAdvancedScreens = enabled;
      renderSubNav(tabs);
      const links = screen.getAllByRole('link');
      expect(
        Object.fromEntries(links.map((link) => [link.textContent, link.getAttribute('href')]))
      ).toEqual(enabled ? { ...available, ...advanced } : available);
    });
  });

  describe('tab of the expert screen', () => {
    const initial = config.features.enableAdvancedScreens;
    afterEach(() => {
      config.features.enableAdvancedScreens = initial;
    });

    it.each(
      (['cpi-admin', 'devops', 'tenant-admin', 'viewer'] as const).flatMap((role) =>
        [false, true].map((enabled) => ({ role, enabled }))
      )
    )('$role, enabled: $enabled', ({ role, enabled }) => {
      vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
      config.features.enableAdvancedScreens = enabled;
      renderSubNav(observabilityTabs);
      const isOperator = role === 'cpi-admin' || role === 'devops';
      expect(screen.queryAllByRole('link', { name: 'Expert Mode' })).toHaveLength(
        enabled && isOperator ? 1 : 0
      );
      expect(screen.getByRole('link', { name: 'Live Calls' })).toBeVisible();
    });
  });

  describe('tab group definitions', () => {
    it('apiCatalogTabs has 3 tabs', () => {
      expect(apiCatalogTabs).toHaveLength(3);
      expect(apiCatalogTabs.map((t) => t.href)).toEqual(['/apis', '/subscriptions', '/contracts']);
    });

    it('consumersTabs has 3 tabs', () => {
      expect(consumersTabs).toHaveLength(3);
      expect(consumersTabs.map((t) => t.href)).toEqual([
        '/consumers',
        '/certificates',
        '/credential-mappings',
      ]);
    });

    it('applicationsTabs has 3 tabs', () => {
      expect(applicationsTabs).toHaveLength(3);
      expect(applicationsTabs.map((t) => t.href)).toEqual([
        '/applications',
        '/webhooks',
        '/security-posture',
      ]);
    });

    it('gatewayTabs has 3 tabs', () => {
      expect(gatewayTabs).toHaveLength(3);
      expect(gatewayTabs.map((t) => t.href)).toEqual(['/gateway', '/gateways', '/drift']);
    });

    it('observabilityTabs exposes the product observability model', () => {
      expect(observabilityTabs).toHaveLength(4);
      expect(observabilityTabs.map((t) => t.label)).toEqual([
        'Gateway Health',
        'Live Calls',
        'Security & Guardrails',
        'Expert Mode',
      ]);
      expect(observabilityTabs.map((t) => t.href)).toEqual([
        '/observability',
        '/observability/live-calls',
        '/observability/security',
        '/observability/grafana',
      ]);
    });
  });

  describe('bidirectional navigation', () => {
    it('shows same tabs on parent and sibling pages', () => {
      // When on /subscriptions (sibling), should show same tabs as /apis (parent)
      renderSubNav(apiCatalogTabs, '/subscriptions');
      expect(screen.getByText('APIs')).toBeInTheDocument();
      expect(screen.getByText('Subscriptions')).toBeInTheDocument();
      expect(screen.getByText('Contracts')).toBeInTheDocument();
    });

    it('handles trailing slash in path', () => {
      renderSubNav(apiCatalogTabs, '/apis/');
      const activeLink = screen.getByText('APIs').closest('a');
      expect(activeLink).toHaveAttribute('aria-current', 'page');
    });
  });

  describe('no active tab when path does not match', () => {
    it('renders all tabs without active state on unrelated path', () => {
      renderSubNav(apiCatalogTabs, '/tenants');
      const links = screen.getAllByRole('link');
      links.forEach((link) => {
        expect(link).not.toHaveAttribute('aria-current');
      });
    });
  });
});
