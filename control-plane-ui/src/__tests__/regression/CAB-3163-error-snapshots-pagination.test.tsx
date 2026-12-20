// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as AuthContext from '../../contexts/AuthContext';
import ErrorSnapshots from '../../pages/ErrorSnapshots';
import { errorSnapshotsService } from '../../services/errorSnapshotsApi';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

describe('regression/CAB-3163', () => {
  beforeEach(() => {
    vi.spyOn(AuthContext, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    vi.spyOn(errorSnapshotsService, 'getFilters').mockResolvedValue({
      triggers: ['5xx'],
      sources: ['stoa'],
      status_codes: [502],
      resolution_statuses: ['unresolved'],
    });
    vi.spyOn(errorSnapshotsService, 'getStats').mockResolvedValue({
      total: 21,
      by_trigger: { '5xx': 1 },
      by_status_code: { 502: 1 },
      resolution_stats: { unresolved: 1, investigating: 0, resolved: 20, ignored: 0 },
      period: {},
    });
    vi.spyOn(errorSnapshotsService, 'getSnapshots').mockImplementation(
      async (filters, page = 1, pageSize = 20) => ({
        items: [],
        total: filters?.trigger || filters?.source || filters?.resolution_status ? 1 : 21,
        page,
        page_size: pageSize,
      })
    );
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('resets to page one when an error snapshot filter changes', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ErrorSnapshots />);

    for (const [name, key, value] of [
      ['Trigger', 'trigger', '5xx'],
      ['Source', 'source', 'stoa'],
      ['Resolution status', 'resolution_status', 'unresolved'],
    ]) {
      await user.click(await screen.findByRole('button', { name: 'Next' }));
      expect(screen.getByText('Page 2 of 2')).toBeVisible();

      const select = screen.getByRole('combobox', { name });
      vi.mocked(errorSnapshotsService.getSnapshots).mockClear();
      await user.selectOptions(select, value);

      expect(errorSnapshotsService.getSnapshots).toHaveBeenNthCalledWith(
        1,
        expect.objectContaining({ [key]: value }),
        1,
        20
      );
      expect(await screen.findByText('Page 1 of 1')).toBeVisible();
      await user.selectOptions(select, '');
    }
  });
});
