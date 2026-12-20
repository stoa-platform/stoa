// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { Link, Route, Routes } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { ToolDetail } from '../../pages/AITools/ToolDetail';
import { mcpGatewayService } from '../../services/mcpGatewayApi';
import { renderWithProviders } from '../../test/helpers';
import type { MCPTool, ToolUsageSummary } from '../../types';

vi.mock('../../services/mcpGatewayApi', () => ({
  mcpGatewayService: { getTool: vi.fn(), getToolUsage: vi.fn() },
}));

function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: Error) => void;
  const promise = new Promise<T>((res, rej) => {
    resolve = res;
    reject = rej;
  });
  return { promise, resolve, reject };
}

const tool: MCPTool = {
  name: 'beta',
  description: 'Second tool',
  inputSchema: { type: 'object', properties: {} },
};

const usage: ToolUsageSummary = {
  period: 'month',
  startDate: '2026-01-01',
  endDate: '2026-01-31',
  totalCalls: 42,
  successRate: 1,
  totalCostUnits: 0,
  avgLatencyMs: 10,
  toolBreakdown: [],
};

async function navigateToBeta() {
  const firstTool = deferred<MCPTool>();
  const firstUsage = deferred<ToolUsageSummary>();
  vi.mocked(mcpGatewayService.getTool).mockImplementation((name) =>
    name === 'alpha' ? firstTool.promise : Promise.resolve(tool)
  );
  vi.mocked(mcpGatewayService.getToolUsage).mockImplementation((name) =>
    name === 'alpha' ? firstUsage.promise : Promise.resolve(usage)
  );

  renderWithProviders(
    <>
      <Link to="/ai-tools/beta">Open beta</Link>
      <Routes>
        <Route path="/ai-tools/:toolName" element={<ToolDetail />} />
      </Routes>
    </>,
    { route: '/ai-tools/alpha' }
  );
  expect(mcpGatewayService.getTool).toHaveBeenCalledWith('alpha');
  expect(mcpGatewayService.getToolUsage).toHaveBeenCalledWith('alpha', { period: 'month' });
  fireEvent.click(screen.getByRole('link', { name: 'Open beta' }));
  await screen.findByRole('heading', { name: 'beta' });
  fireEvent.click(screen.getByRole('button', { name: 'Usage' }));
  expect(screen.getByText('42')).toBeInTheDocument();
  return { firstTool, firstUsage };
}

describe('regression/ToolDetail navigation', () => {
  beforeEach(() => {
    vi.resetAllMocks();
  });

  it('ignores late tool and usage responses after navigation', async () => {
    const { firstTool, firstUsage } = await navigateToBeta();
    await act(async () => {
      firstTool.resolve({ ...tool, name: 'alpha' });
      firstUsage.resolve({ ...usage, totalCalls: 17 });
    });

    expect(screen.getByRole('heading', { name: 'beta' })).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.queryByText('17')).not.toBeInTheDocument();
  });

  it('ignores a stale tool rejection after navigation', async () => {
    const { firstTool, firstUsage } = await navigateToBeta();
    await act(async () => {
      firstTool.reject(new Error('Could not load alpha'));
      firstUsage.resolve({ ...usage, totalCalls: 17 });
    });

    expect(screen.queryByText('Could not load alpha')).not.toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'beta' })).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
  });
});
