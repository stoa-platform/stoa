// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { ToastProvider } from '@stoa/shared/components/Toast';
import { screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ToolAllowListModal } from '../../pages/FederationAccounts/ToolAllowListModal';
import { federationService } from '../../services/federationApi';
import { mcpGatewayService } from '../../services/mcpGatewayApi';
import { renderWithProviders } from '../../test/helpers';
import type { ToolAllowListResponse } from '../../types';

vi.mock('../../services/federationApi', () => ({
  federationService: { getToolAllowList: vi.fn() },
}));
vi.mock('../../services/mcpGatewayApi', () => ({
  mcpGatewayService: { getTools: vi.fn() },
}));

describe('regression/tool-allow-list-save', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('keeps Save disabled when the catalog loads before the allow list', async () => {
    let resolveAllowList!: (value: ToolAllowListResponse) => void;
    const pending = new Promise<ToolAllowListResponse>((resolve) => {
      resolveAllowList = resolve;
    });
    vi.mocked(federationService.getToolAllowList).mockReturnValue(pending);
    vi.mocked(mcpGatewayService.getTools).mockResolvedValue({
      tools: [
        { name: 'search', description: 'Search', inputSchema: { type: 'object', properties: {} } },
      ],
      totalCount: 1,
    });

    renderWithProviders(
      <ToastProvider>
        <ToolAllowListModal
          tenantId="tenant-1"
          masterId="master-1"
          subAccountId="sub-1"
          subAccountName="Partner"
          isAdmin
          onClose={vi.fn()}
          onSaved={vi.fn()}
        />
      </ToastProvider>
    );

    const save = await screen.findByRole('button', { name: 'Save' });
    expect(save).toBeDisabled();

    resolveAllowList({ sub_account_id: 'sub-1', allowed_tools: ['search'] });
    await waitFor(() => expect(save).toBeEnabled());
    expect(await screen.findByText('1 tool selected')).toBeInTheDocument();
  });
});
