// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ExportConfigModal } from '../../components/subscriptions/ExportConfigModal';
import { mockServerSubscription, renderWithProviders } from '../../test/helpers';

describe('regression/export-config-clipboard', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('handles clipboard unavailability and clears the alert on close', async () => {
    vi.stubGlobal('navigator', {});
    const subscription = { ...mockServerSubscription(), tool_id: 'Weather Tool', expires_at: null };
    renderWithProviders(<ExportConfigModal subscription={subscription} isOpen onClose={vi.fn()} />);
    fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: 'my-client' } });
    fireEvent.change(screen.getByLabelText('Client Secret'), { target: { value: 'example' } });
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    expect(await screen.findByRole('alert')).toHaveTextContent(/Download/);

    fireEvent.click(screen.getByRole('button', { name: 'Close' }));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
