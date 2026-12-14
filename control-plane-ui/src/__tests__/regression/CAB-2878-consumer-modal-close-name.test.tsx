// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ToastProvider } from '@stoa/shared/components/Toast';
import { ConsumerDetailModal } from '@/components/ConsumerDetailModal';
import { renderWithProviders } from '@/test/helpers';
import type { Consumer } from '@/types';

vi.mock('@/hooks/useEnvironmentMode', () => ({
  useEnvironmentMode: () => ({ canEdit: false }),
}));

const consumer: Consumer = {
  id: 'consumer-1',
  tenant_id: 'tenant-1',
  external_id: 'ext-001',
  name: 'Test consumer',
  email: 'consumer@example.com',
  status: 'active',
  company: null,
  consumer_metadata: null,
  created_by: null,
  description: null,
  keycloak_user_id: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

describe('regression/CAB-2878', () => {
  it('closes consumer details with Enter on the named close button', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    renderWithProviders(
      <ToastProvider>
        <ConsumerDetailModal consumer={consumer} tenantId={consumer.tenant_id} onClose={onClose} />
      </ToastProvider>
    );

    const closeButton = screen.getByRole('button', { name: 'Close consumer details' });
    expect(closeButton.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    await user.tab();
    expect(closeButton).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
