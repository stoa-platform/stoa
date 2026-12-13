import { beforeEach, describe, expect, it, vi } from 'vitest';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { useAuth } from '../../contexts/AuthContext';
import ErrorSnapshots from '../../pages/ErrorSnapshots';
import { errorSnapshotsService } from '../../services/errorSnapshotsApi';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import type { ErrorSnapshotSummary } from '../../types';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));
vi.mock('../../services/errorSnapshotsApi', () => ({
  errorSnapshotsService: {
    getSnapshots: vi.fn(),
    getStats: vi.fn(),
    getFilters: vi.fn(),
    getSnapshot: vi.fn(),
  },
}));

const snapshot: ErrorSnapshotSummary = {
  id: 'SNP-20260115-094512-a1b2c3d4',
  timestamp: '2026-01-15T09:45:12.345Z',
  tenant_id: 'oasis-gunters',
  trigger: '5xx',
  status: 502,
  method: 'POST',
  path: '/api/v1/payments',
  duration_ms: 30042,
  source: 'stoa',
  resolution_status: 'unresolved',
};

describe('regression/CAB-3017', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(errorSnapshotsService.getSnapshots).mockResolvedValue({
      items: [snapshot],
      total: 1,
      page: 1,
      page_size: 20,
    });
    vi.mocked(errorSnapshotsService.getStats).mockResolvedValue({
      total: 1,
      by_trigger: { '5xx': 1 },
      by_status_code: { 502: 1 },
      resolution_stats: { unresolved: 1, investigating: 0, resolved: 0, ignored: 0 },
      period: {},
    });
    vi.mocked(errorSnapshotsService.getFilters).mockResolvedValue({
      triggers: [snapshot.trigger],
      sources: [snapshot.source],
      status_codes: [snapshot.status],
      resolution_statuses: [snapshot.resolution_status],
    });
    vi.mocked(errorSnapshotsService.getSnapshot).mockResolvedValue({
      ...snapshot,
      request: { method: snapshot.method, path: snapshot.path, headers: {}, query_params: {} },
      response: { status: snapshot.status, duration_ms: snapshot.duration_ms, headers: {} },
      routing: {},
      backend_state: { health: 'unknown' },
      environment: {},
      masked_fields: [],
      trace_id: 'payment-trace',
    });
  });

  it('expands and collapses the snapshot details with one button click per change', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ErrorSnapshots />);

    const toggle = await screen.findByRole('button', { name: 'Snapshot details' });
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(errorSnapshotsService.getSnapshot).not.toHaveBeenCalled();

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'true');
    expect(await screen.findByText('payment-trace')).toBeVisible();
    expect(errorSnapshotsService.getSnapshot).toHaveBeenCalledWith(snapshot.id);

    await user.click(toggle);
    expect(toggle).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('payment-trace')).not.toBeInTheDocument();
    expect(errorSnapshotsService.getSnapshot).toHaveBeenCalledTimes(1);
  });
});
