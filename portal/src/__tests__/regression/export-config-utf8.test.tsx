// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { ExportConfigModal } from '../../components/subscriptions/ExportConfigModal';
import { mockServerSubscription, renderWithProviders } from '../../test/helpers';

it('encodes both MCP export fields as UTF-8 before Base64', () => {
  const subscription = { ...mockServerSubscription(), tool_id: 'Weather Tool', expires_at: null };
  renderWithProviders(<ExportConfigModal subscription={subscription} isOpen onClose={vi.fn()} />);

  fireEvent.change(screen.getByLabelText('Client ID'), { target: { value: 'café' } });
  fireEvent.change(screen.getByLabelText('Client Secret'), { target: { value: '€' } });

  const preview = screen.getByText(/mcpServers/);
  expect(preview).toHaveTextContent('"Basic Y2Fmw6k64oKs"');
});
