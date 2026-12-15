import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, waitFor, within } from '@testing-library/react';
import { createAuthMock } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import type { PersonaRole } from '../../test/helpers';

// Mock AuthContext
vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

// Mock api service
vi.mock('../../services/api', () => ({
  apiService: {
    setAuthToken: vi.fn(),
    clearAuthToken: vi.fn(),
    getGatewayModeStats: vi.fn().mockResolvedValue({
      total_gateways: 13,
      modes: [
        { mode: 'edge-mcp', total: 6, online: 5, offline: 0, degraded: 1 },
        { mode: 'sidecar', total: 3, online: 2, offline: 1, degraded: 0 },
        { mode: 'proxy', total: 1, online: 1, offline: 0, degraded: 0 },
        { mode: 'shadow', total: 0, online: 0, offline: 0, degraded: 0 },
        { mode: 'connect', total: 3, online: 3, offline: 0, degraded: 0 },
      ],
    }),
  },
}));

// Mock shared components
vi.mock('@stoa/shared/components/Skeleton', () => ({
  CardSkeleton: () => <div data-testid="card-skeleton" />,
}));

import { GatewayModesDashboard } from './GatewayModesDashboard';

function renderComponent() {
  return render(<GatewayModesDashboard />);
}

describe('GatewayModesDashboard', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
  });

  it('renders the heading', async () => {
    renderComponent();
    expect(await screen.findByRole('heading', { name: 'Gateway Modes' })).toBeInTheDocument();
  });

  it('renders the subtitle with ADR reference', async () => {
    renderComponent();
    // ADR-024 appears in both subtitle and architecture section
    await waitFor(() => {
      expect(screen.getAllByText(/ADR-024/).length).toBeGreaterThanOrEqual(1);
    });
  });

  it('shows total gateways count', async () => {
    renderComponent();
    await waitFor(() => {
      expect(screen.getByText('13')).toBeInTheDocument();
    });
    expect(screen.getByText('Total STOA Gateways')).toBeInTheDocument();
  });

  it('shows all five gateway modes', async () => {
    renderComponent();
    const titles = await screen.findAllByRole('heading', { level: 3 });
    expect(titles.map((title) => title.textContent)).toEqual([
      'Edge MCP',
      'Sidecar runtime',
      'Proxy',
      'Shadow',
      'STOA Link',
    ]);
    for (const title of titles) {
      expect(title).toBeVisible();
    }
  });

  it('shows mode descriptions', async () => {
    renderComponent();
    // Mode descriptions appear in both mode cards and architecture section
    await waitFor(() => {
      expect(screen.getAllByText(/MCP protocol with SSE transport/).length).toBeGreaterThanOrEqual(
        1
      );
    });
    expect(screen.getAllByText(/Policy enforcement/).length).toBeGreaterThanOrEqual(1);
  });

  it('shows instance counts per mode', async () => {
    renderComponent();
    await waitFor(() => {
      expect(screen.getByText('6')).toBeInTheDocument(); // edge-mcp total
    });
    // sidecar=3 and connect=3 both show '3', so use getAllByText
    expect(screen.getAllByText('3').length).toBeGreaterThanOrEqual(2);
  });

  it('shows architecture section', async () => {
    renderComponent();
    await waitFor(() => {
      expect(screen.getByText(/STOA Gateway Architecture/)).toBeInTheDocument();
    });
  });

  it('shows 5 Deployment Modes label', async () => {
    renderComponent();
    await waitFor(() => {
      expect(screen.getByText('5 Deployment Modes')).toBeInTheDocument();
    });
  });

  it('shows STOA Link for the connect agent and preserves its filter and stats', async () => {
    const { container } = renderComponent();
    const linkTitle = await screen.findByRole('heading', { level: 3, name: 'STOA Link' });
    const sidecarTitle = screen.getByRole('heading', { level: 3, name: 'Sidecar runtime' });
    // Regression for CAB-2559: the card container is the closest ancestor holding the footer link.
    function cardOf(title: HTMLElement): HTMLElement {
      let node: HTMLElement | null = title.parentElement;
      while (node && !node.querySelector('a')) {
        node = node.parentElement;
      }
      if (!node) throw new Error(`No card container found for ${title.textContent}`);
      return node;
    }
    const linkCard = cardOf(linkTitle);
    const sidecarCard = cardOf(sidecarTitle);
    expect(linkCard).not.toBe(sidecarCard);
    expect(linkCard).not.toContainElement(sidecarTitle);
    expect(sidecarCard).not.toContainElement(linkTitle);

    const link = within(linkCard);
    expect(
      link.getByText(
        'STOA Link is a lightweight agent that links third-party gateways to the STOA Control Plane.'
      )
    ).toBeVisible();
    const linkFilter = link.getByRole('link', { name: 'View STOA Link gateways →' });
    expect(linkFilter).toBeVisible();
    expect(linkFilter).toHaveAttribute('href', '/gateways?mode=connect');

    const sidecar = within(sidecarCard);
    expect(
      sidecar.getByText('Policy enforcement runtime for proven same-pod Kubernetes sidecars')
    ).toBeVisible();
    expect(sidecar.getByRole('link', { name: 'View Sidecar runtime gateways →' })).toHaveAttribute(
      'href',
      '/gateways?mode=sidecar'
    );

    const architectureTitle = screen.getByRole('heading', {
      level: 2,
      name: 'STOA Gateway Architecture (ADR-024)',
    });
    const architecture = within(architectureTitle.parentElement!);
    expect(
      architecture.getByText(
        'This dashboard shows four STOA Gateway runtime modes and the STOA Link agent.'
      )
    ).toBeVisible();
    const linkEntry = architecture.getByText('STOA Link:').closest('li');
    const sidecarEntry = architecture.getByText('Sidecar runtime:').closest('li');
    expect(linkEntry).not.toBe(sidecarEntry);
    expect(linkEntry).toHaveTextContent(
      'STOA Link: A lightweight agent that links third-party gateways (Kong, Gravitee, webMethods) ' +
        'to the STOA Control Plane. It is distinct from the same-pod Kubernetes sidecar runtime.'
    );
    expect(sidecarEntry).toHaveTextContent(
      'Sidecar runtime: Policy enforcement for same-pod Kubernetes sidecars'
    );
    expect(container).not.toHaveTextContent('Connect');

    function expectStats(card: HTMLElement, expected: Record<string, number>) {
      const { getByText } = within(card);
      for (const [label, value] of Object.entries(expected)) {
        expect(getByText(label).previousElementSibling?.textContent).toBe(String(value));
      }
    }

    expectStats(linkCard, { instances: 3, online: 3, degraded: 0, offline: 0 });
    expectStats(sidecarCard, { instances: 3, online: 2, degraded: 0, offline: 1 });
    expect(screen.getByText('Total STOA Gateways').nextElementSibling?.textContent).toBe('13');
  });

  describe.each<PersonaRole>(['cpi-admin', 'tenant-admin', 'devops', 'viewer'])(
    '%s persona',
    (role) => {
      it('renders the page', async () => {
        vi.mocked(useAuth).mockReturnValue(createAuthMock(role));
        renderComponent();
        expect(await screen.findByRole('heading', { name: 'Gateway Modes' })).toBeInTheDocument();
      });
    }
  );
});
