// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { TenantChatSettings } from '../../pages/TenantChatSettings';
import { apiService } from '../../services/api';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

afterEach(() => {
  vi.restoreAllMocks();
});

it('keeps chat settings disabled when loading fails', async () => {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('tenant-admin'));
  vi.spyOn(apiService, 'getChatSettings').mockRejectedValue(new Error('offline'));

  renderWithProviders(<TenantChatSettings />);

  expect(await screen.findByText('Failed to load settings: offline')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Save Settings' })).toBeDisabled();
  expect(screen.getByRole('spinbutton')).toBeDisabled();
  for (const toggle of screen.getAllByRole('switch')) {
    expect(toggle).toBeDisabled();
  }
});
