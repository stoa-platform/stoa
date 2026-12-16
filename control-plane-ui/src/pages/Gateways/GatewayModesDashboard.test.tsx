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

async function findCard(name: string) {
  const title = await screen.findByRole('heading', { level: 3, name });
  // The card is the nearest ancestor containing the footer link.
  let card = title.parentElement;
  while (card && !card.querySelector('a')) {
    card = card.parentElement;
  }
  if (!card) throw new Error(`No card found for ${name}`);
  const queries = within(card);
  expect(queries.getByRole('heading', { level: 3 })).toBe(title);
  return queries;
}

function expectStats(card: ReturnType<typeof within>, expected: Record<string, number>) {
  for (const [label, value] of Object.entries(expected)) {
    const row = card.getByText(label).parentElement!;
    expect(within(row).getByText(String(value))).toBeVisible();
  }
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
    const edge = await findCard('Edge MCP');
    const link = await findCard('STOA Link');
    const sidecar = await findCard('Sidecar runtime');
    expect(edge.getByText(/MCP protocol with SSE transport/)).toBeVisible();
    expect(
      link.getByText('Lightweight agent bridging third-party gateways to the Control Plane')
    ).toBeVisible();
    expect(
      sidecar.getByText('Policy enforcement runtime for proven same-pod Kubernetes sidecars')
    ).toBeVisible();
  });

  it('shows instance counts per mode', async () => {
    renderComponent();
    expectStats(await findCard('Edge MCP'), { instances: 6 });
    expectStats(await findCard('Sidecar runtime'), { instances: 3 });
    expectStats(await findCard('STOA Link'), { instances: 3 });
  });

  it('shows architecture section', async () => {
    renderComponent();
    const architectureTitle = await screen.findByRole('heading', {
      level: 2,
      name: 'STOA Gateway Architecture (ADR-024)',
    });
    expect(architectureTitle).toBeVisible();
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
      'STOA Link: Lightweight agent bridging third-party gateways (Kong, Gravitee, webMethods) ' +
        'to the Control Plane'
    );
    expect(sidecarEntry).toHaveTextContent(
      'Sidecar runtime: Policy enforcement for same-pod Kubernetes sidecars'
    );
  });

  it('shows 5 Deployment Modes label', async () => {
    renderComponent();
    await waitFor(() => {
      expect(screen.getByText('5 Deployment Modes')).toBeInTheDocument();
    });
  });

  it('shows STOA Link for the connect agent and preserves its filter and stats', async () => {
    const { container } = renderComponent();
    const link = await findCard('STOA Link');
    const sidecar = await findCard('Sidecar runtime');
    const linkFilter = link.getByRole('link', { name: 'View STOA Link gateways →' });
    expect(linkFilter).toBeVisible();
    expect(linkFilter).toHaveAttribute('href', '/gateways?mode=connect');
    expect(sidecar.getByRole('link', { name: 'View Sidecar runtime gateways →' })).toHaveAttribute(
      'href',
      '/gateways?mode=sidecar'
    );
    expect(container).not.toHaveTextContent('Connect');

    expectStats(link, { instances: 3, online: 3, degraded: 0, offline: 0 });
    expectStats(sidecar, { instances: 3, online: 2, degraded: 0, offline: 1 });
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
