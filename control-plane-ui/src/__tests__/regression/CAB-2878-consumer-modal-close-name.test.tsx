// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { ToastProvider } from '@stoa/shared/components/Toast';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { ConsumerDetailModal } from '../../components/ConsumerDetailModal';
import { renderWithProviders } from '../../test/helpers';
import type { Consumer } from '../../types';

vi.mock('../../hooks/useEnvironmentMode', () => ({
  useEnvironmentMode: () => ({ canEdit: false }),
}));

describe('regression/CAB-2878', () => {
  it('closes consumer details from the named close button using the keyboard', async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();
    const consumer: Consumer = {
      id: 'consumer-1',
      tenant_id: 'tenant-1',
      external_id: 'ext-001',
      name: 'Alice',
      email: 'alice@example.com',
      status: 'active',
      company: null,
      description: null,
      consumer_metadata: null,
      keycloak_user_id: null,
      created_by: null,
      created_at: '2026-01-01T00:00:00Z',
      updated_at: '2026-01-01T00:00:00Z',
    };

    renderWithProviders(
      <ToastProvider>
        <ConsumerDetailModal consumer={consumer} tenantId={consumer.tenant_id} onClose={onClose} />
      </ToastProvider>
    );

    const close = screen.getByRole('button', { name: 'Close consumer details' });
    expect(close.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    await user.tab();
    expect(close).toHaveFocus();
    await user.keyboard('{Enter}');
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});
