import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import { createAuthMock } from '../../test/helpers';
import { GatewayModesDashboard } from '../../pages/Gateways/GatewayModesDashboard';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

vi.mock('../../services/api', () => ({
  apiService: {
    getGatewayModeStats: async () => ({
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

describe('regression/CAB-2559', () => {
  it('keeps the connect filter on the STOA Link gateway link', async () => {
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    render(<GatewayModesDashboard />);

    expect(await screen.findByRole('heading', { name: 'Gateway Modes' })).toBeVisible();
    expect(await screen.findByText('13')).toBeVisible();

    const link = await screen.findByRole('link', { name: 'View STOA Link gateways →' });
    expect(link).toBeVisible();
    expect(link).toHaveAttribute('href', '/gateways?mode=connect');
  });
});
