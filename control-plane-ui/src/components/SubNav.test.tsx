/**
 * SubNav component tests (CAB-1785)
 */

import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, it, expect } from 'vitest';
import { config } from '../config';
import { SubNav } from './SubNav';
import {
  apiCatalogTabs,
  consumersTabs,
  applicationsTabs,
  gatewayTabs,
  observabilityTabs,
} from './subNavGroups';

function renderSubNav(tabs: typeof apiCatalogTabs, initialPath = '/') {
  return render(
    <MemoryRouter initialEntries={[initialPath]}>
      <SubNav tabs={tabs} />
    </MemoryRouter>
  );
}

describe('SubNav', () => {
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

  it.each([
    { enabled: false, consumers: 2, applications: 2, observability: 2 },
    { enabled: true, consumers: 3, applications: 3, observability: 4 },
  ])('filters the tabs of advanced screens (enabled: $enabled)', ({ enabled, ...expected }) => {
    config.features.enableAdvancedScreens = enabled;
    const groups = {
      consumers: consumersTabs,
      applications: applicationsTabs,
      observability: observabilityTabs,
    };
    for (const [name, tabs] of Object.entries(groups)) {
      const { unmount } = renderSubNav(tabs);
      expect(screen.getAllByRole('link')).toHaveLength(expected[name as keyof typeof expected]);
      unmount();
    }
    config.features.enableAdvancedScreens = false;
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
