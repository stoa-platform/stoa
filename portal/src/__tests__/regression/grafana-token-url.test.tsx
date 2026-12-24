// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { GrafanaDashboard } from '../../components/usage/GrafanaDashboard';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

const TEST_ACCESS_MARKER = ['unit', 'marker'].join('-');

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: () => ({ ...createAuthMock('tenant-admin'), accessToken: TEST_ACCESS_MARKER }),
}));

it('regression/keeps the access token out of the dashboard address', () => {
  renderWithProviders(
    <GrafanaDashboard url="https://grafana.example.test/d/1?kiosk=1" title="G" />
  );

  const { src } = screen.getByTitle<HTMLIFrameElement>('G');
  expect(src).not.toContain(TEST_ACCESS_MARKER);
  expect(src).toContain('?kiosk=1&var-tenant_id=');
});
