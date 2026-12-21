// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ToolDetail } from '../../pages/AITools/ToolDetail';
import { mcpGatewayService } from '../../services/mcpGatewayApi';
import { renderWithProviders } from '../../test/helpers';

const inputSchema = { type: 'object', properties: { query: { type: 'string' } } } as const;
const writeText = vi.mocked(navigator.clipboard.writeText);

const toolPage = (name: string) => (
  <Routes location={`/ai-tools/${name}`}>
    <Route path="/ai-tools/:toolName" element={<ToolDetail />} />
  </Routes>
);

async function expectCopyFailure() {
  const { rerender } = renderWithProviders(toolPage('search'));
  fireEvent.click(await screen.findByRole('button', { name: 'Schema' }));
  const copy = screen.getByRole('button', { name: 'Copy JSON' });
  fireEvent.click(copy);
  expect(await screen.findByRole('alert')).toHaveTextContent(/clipboard/i);
  expect(screen.getByText(/"query"/)).toBeVisible();
  return { copy, rerender };
}

async function copyAndRetry() {
  const { copy } = await expectCopyFailure();
  vi.unstubAllGlobals();
  fireEvent.click(copy);
  await waitFor(() => expect(screen.queryByRole('alert')).not.toBeInTheDocument());
  expect(writeText).toHaveBeenLastCalledWith(JSON.stringify(inputSchema, null, 2));
}

describe('regression/CAB-2080', () => {
  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    const tool = { description: 'Search records', inputSchema };
    vi.spyOn(mcpGatewayService, 'getTool').mockImplementation(async (name) => ({ name, ...tool }));
    vi.spyOn(mcpGatewayService, 'getToolUsage').mockRejectedValue(new Error('No usage data'));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('shows a clipboard error and clears it after a successful schema copy', async () => {
    writeText.mockRejectedValueOnce(new Error('Permission denied'));
    await copyAndRetry();
  });

  it('allows a retry when the clipboard is unavailable', async () => {
    vi.stubGlobal('navigator', { clipboard: undefined });
    await copyAndRetry();
  });

  it('clears the clipboard error when the tool changes', async () => {
    writeText.mockRejectedValueOnce(new Error('Permission denied'));
    const { rerender } = await expectCopyFailure();
    rerender(toolPage('other'));
    await screen.findByRole('heading', { name: 'other' });
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
