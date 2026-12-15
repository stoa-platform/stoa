import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { GatewayModesDashboard } from '../../pages/Gateways/GatewayModesDashboard';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ isReady: true }),
}));

vi.mock('../../services/api', () => ({
  apiService: {
    getGatewayModeStats: async () => ({
      total_gateways: 1,
      modes: [{ mode: 'connect', total: 1, online: 1, offline: 0, degraded: 0 }],
    }),
  },
}));

describe('regression/CAB-2559', () => {
  it('keeps the connect filter on the STOA Link gateway link', async () => {
    render(<GatewayModesDashboard />);

    const link = await screen.findByRole('link', { name: 'View STOA Link gateways →' });
    expect(link).toBeVisible();
    expect(link).toHaveAttribute('href', '/gateways?mode=connect');
  });
});
