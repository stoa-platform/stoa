// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import ErrorSnapshots from '../../pages/ErrorSnapshots';
import { errorSnapshotsService } from '../../services/errorSnapshotsApi';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import type { ErrorSnapshotDetail, ErrorSnapshotSummary } from '../../types';

vi.mock('../../services/errorSnapshotsApi', () => ({
  errorSnapshotsService: {
    getSnapshots: vi.fn(),
    getStats: vi.fn(),
    getFilters: vi.fn(),
    getSnapshot: vi.fn(),
    updateResolution: vi.fn(),
    generateReplay: vi.fn(),
  },
}));

const payments: ErrorSnapshotSummary = {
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
const orders = { ...payments, id: 'SNP-20260115-094512-e5f6a7b8', path: '/api/v1/orders' };

function renderSnapshots(items: ErrorSnapshotSummary[]) {
  const total = items.length;
  vi.mocked(errorSnapshotsService.getSnapshots).mockResolvedValue({
    items,
    total,
    page: 1,
    page_size: 20,
  });
  vi.mocked(errorSnapshotsService.getStats).mockResolvedValue({
    total,
    by_trigger: { '5xx': total },
    by_status_code: { 502: total },
    resolution_stats: { unresolved: total, investigating: 0, resolved: 0, ignored: 0 },
    period: {},
  });
  vi.mocked(errorSnapshotsService.getSnapshot).mockImplementation(
    async (id): Promise<ErrorSnapshotDetail> => {
      const snapshot = items.find((item) => item.id === id);
      if (!snapshot) throw new Error(`Unexpected snapshot: ${id}`);
      const { method, path, status, duration_ms, ...metadata } = snapshot;
      return {
        ...metadata,
        request: { method, path, headers: {}, query_params: {} },
        response: { status, duration_ms, headers: {} },
        routing: {},
        backend_state: { health: 'unknown' },
        environment: {},
        masked_fields: [],
      };
    }
  );
  renderWithProviders(<ErrorSnapshots />);
}

describe('regression/CAB-3017', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.mocked(errorSnapshotsService.getFilters).mockResolvedValue({
      triggers: ['5xx'],
      sources: ['stoa'],
      status_codes: [502],
      resolution_statuses: ['unresolved', 'investigating', 'resolved', 'ignored'],
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('loads details once and expands and collapses the snapshot from its button', async () => {
    renderSnapshots([payments]);
    const button = await screen.findByRole('button', { name: 'Snapshot details' });
    expect(button).toHaveAttribute('type', 'button');
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(screen.queryByText('Set status:')).not.toBeInTheDocument();
    expect(errorSnapshotsService.getSnapshot).not.toHaveBeenCalled();

    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    expect(await screen.findByText('Set status:')).toBeVisible();
    expect(screen.getByRole('heading', { name: 'Request' })).toBeVisible();
    expect(errorSnapshotsService.getSnapshot).toHaveBeenCalledTimes(1);
    expect(errorSnapshotsService.getSnapshot).toHaveBeenCalledWith(payments.id);

    fireEvent.click(button);
    expect(button).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('Set status:')).not.toBeInTheDocument();
    expect(screen.queryByRole('heading', { name: 'Request' })).not.toBeInTheDocument();
    expect(errorSnapshotsService.getSnapshot).toHaveBeenCalledTimes(1);
  });

  it('keeps only the selected snapshot expanded when switching rows', async () => {
    renderSnapshots([payments, orders]);
    const buttons = await screen.findAllByRole('button', { name: 'Snapshot details' });
    expect(buttons).toHaveLength(2);
    for (const button of buttons) {
      expect(button).toHaveAttribute('type', 'button');
      expect(button).toHaveAttribute('aria-expanded', 'false');
    }

    fireEvent.click(buttons[0]);
    expect(await screen.findByTitle(payments.path)).toBeVisible();
    expect(buttons[0]).toHaveAttribute('aria-expanded', 'true');
    expect(buttons[1]).toHaveAttribute('aria-expanded', 'false');

    fireEvent.click(buttons[1]);
    expect(await screen.findByTitle(orders.path)).toBeVisible();
    expect(screen.queryByTitle(payments.path)).not.toBeInTheDocument();
    expect(buttons[0]).toHaveAttribute('aria-expanded', 'false');
    expect(buttons[1]).toHaveAttribute('aria-expanded', 'true');
    expect(errorSnapshotsService.getSnapshot).toHaveBeenCalledTimes(2);
    expect(errorSnapshotsService.getSnapshot).toHaveBeenNthCalledWith(1, payments.id);
    expect(errorSnapshotsService.getSnapshot).toHaveBeenNthCalledWith(2, orders.id);
  });

  it('opens from the summary and stays open when the resolution badge is clicked', async () => {
    renderSnapshots([payments]);
    const button = await screen.findByRole('button', { name: 'Snapshot details' });
    const summary = within(button.parentElement!);
    fireEvent.click(summary.getByText(payments.path));
    expect(await screen.findByText('Set status:')).toBeVisible();
    expect(button).toHaveAttribute('aria-expanded', 'true');

    fireEvent.click(summary.getByRole('button', { name: 'Unresolved' }));
    expect(button).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('Set status:')).toBeVisible();
  });
});
