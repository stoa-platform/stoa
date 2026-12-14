// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { AdminSettings } from '../../pages/AdminSettings';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

const mutate = vi.hoisted(() => vi.fn());

vi.mock('../../hooks/usePlatformSettings', () => ({
  usePlatformSettings: () => ({
    data: {
      settings: [
        {
          key: 'platform.name',
          value: 'STOA Platform',
          category: 'general',
          description: 'Platform display name',
          editable: true,
          updated_at: '2024-06-10T12:00:00Z',
        },
      ],
      total: 1,
    },
    isLoading: false,
    error: null,
  }),
  useUpdatePlatformSetting: () => ({ mutate, isPending: false }),
}));

describe('regression/CAB-3014', () => {
  let user: ReturnType<typeof userEvent.setup>;

  beforeEach(async () => {
    mutate.mockReset();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    user = userEvent.setup();
    renderWithProviders(<AdminSettings />);
    await user.click(screen.getByRole('button', { name: 'Edit' }));
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  async function changeValue() {
    const input = screen.getByRole('textbox', { name: 'Value for platform.name' });
    await user.clear(input);
    await user.type(input, 'Updated Platform');
    expect(input).toHaveValue('Updated Platform');
  }

  function expectEditModeClosed() {
    const input = screen.queryByRole('textbox', { name: 'Value for platform.name' });
    expect(input).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Edit' })).toBeVisible();
  }

  it('names both inline buttons and hides their decorative icons', () => {
    const save = screen.getByRole('button', { name: 'Save setting' });
    const cancel = screen.getByRole('button', { name: 'Cancel editing' });

    for (const button of [save, cancel]) {
      expect(button).toHaveAttribute('type', 'button');
      expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    }
  });

  it('discards the edit without saving when Enter activates Cancel editing', async () => {
    await changeValue();
    const cancel = screen.getByRole('button', { name: 'Cancel editing' });
    cancel.focus();
    expect(cancel).toHaveFocus();
    await user.keyboard('{Enter}');

    expectEditModeClosed();
    expect(screen.getByText('STOA Platform')).toBeVisible();
    expect(mutate).not.toHaveBeenCalled();
  });

  it('saves the updated setting once and exits edit mode', async () => {
    await changeValue();
    await user.click(screen.getByRole('button', { name: 'Save setting' }));

    expect(mutate).toHaveBeenCalledTimes(1);
    expect(mutate).toHaveBeenCalledWith({ key: 'platform.name', value: 'Updated Platform' });
    expectEditModeClosed();
  });
});
