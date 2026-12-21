// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import i18n from 'i18next';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import * as auth from '../../contexts/AuthContext';
import { AuditLog } from '../../pages/AuditLog';
import { createAuthMock, renderWithProviders } from '../../test/helpers';

const mockGet = vi.hoisted(() => vi.fn());
vi.mock('../../services/api', () => ({ apiService: { get: mockGet } }));

const base = '/v1/audit/gregarious-games';
const list = vi.fn();
const download = vi.fn();
const button = (name: string) => screen.getByRole('button', { name });
const click = (name: string) => act(async () => void fireEvent.click(button(name)));
const advance = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));
const csvError = 'Failed to export as CSV';
const emptyList = { data: { entries: [], total: 0 } };

describe('regression/CAB-3175', () => {
  beforeEach(async () => {
    vi.useFakeTimers();
    await i18n.changeLanguage('en');
    localStorage.clear();
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
    list.mockReset().mockResolvedValue(emptyList);
    download.mockReset().mockRejectedValue(new Error('Export failed'));
    mockGet.mockReset().mockImplementation(async (url: string) => {
      if (url === base) return list();
      if (url === `${base}/actions`) return { data: { actions: [] } };
      if (url === `${base}/stats`) return { data: { total_events: list.mock.calls.length } };
      if (url.startsWith(`${base}/export/`)) return download(url);
      throw new Error(`Unexpected request: ${url}`);
    });
    await act(async () => void renderWithProviders(<AuditLog />));
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
    localStorage.clear();
  });

  it('keeps export errors separate from refresh retries', async () => {
    const status = screen.getByTestId('audit-refresh-status');
    vi.setSystemTime(Date.now() + 60_000);
    await click('Export CSV');
    expect(screen.getByText(csvError)).toBeVisible();
    expect(screen.queryByText(/Refresh failed|retrying/i)).not.toBeInTheDocument();
    expect(button('Export CSV')).toBeEnabled();
    expect(button('Export options')).toBeEnabled();
    expect(status).toHaveTextContent('1 min ago');

    await click('Refresh');
    expect(screen.getByText('2')).toBeVisible();
    expect(status).toHaveTextContent('Last refreshed just now');
    expect(screen.getByText(csvError)).toBeVisible();

    vi.setSystemTime(Date.now() + 60_000);
    await expectNextRefresh(30);
    expect(screen.getByText('3')).toBeVisible();
    expect(status).toHaveTextContent('Last refreshed just now');
    expect(download.mock.calls).toEqual([[`${base}/export/csv`]]);
  });

  it('replaces a CSV error with a JSON error without scheduling a retry', async () => {
    await click('Export CSV');
    await click('Export options');
    await click('Export JSON');
    expect(download).toHaveBeenLastCalledWith(`${base}/export/json`);
    expect(screen.getByRole('alert')).toHaveTextContent('Failed to export as JSON');
    expect(screen.queryByText(/Failed to export as CSV|Refresh failed|retrying/i)).toBeNull();
  });

  async function failBoth() {
    list.mockRejectedValue(new Error('Refresh failed'));
    await click('Refresh');
    await click('Export CSV');
    expect(screen.getByText(/retrying in 60s/)).toBeVisible();
    expect(screen.getByTestId('audit-export-error')).toHaveTextContent(csvError);
  }

  it.each([
    ['export', csvError, /retrying in 60s/],
    ['refresh', /Refresh failed/, csvError],
  ] as const)('dismisses only the %s error', async (kind, dismissed, remaining) => {
    await failBoth();
    await advance(10_000);
    mockGet.mockClear();
    await click(`Dismiss ${kind} error`);
    expect(screen.queryByText(dismissed)).toBeNull();
    expect(screen.getByText(remaining)).toBeVisible();
    await advance(49_999);
    expect(mockGet).not.toHaveBeenCalled();
    await advance(1);
    expect(mockGet).toHaveBeenCalledWith(base, expect.anything());
  });

  it('clears only the export error once the download succeeds', async () => {
    await failBoth();
    vi.stubGlobal('URL', { createObjectURL: vi.fn(() => 'blob:audit'), revokeObjectURL: vi.fn() });
    const save = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => undefined);
    let finish!: () => void;
    const pending = new Promise((resolve) => {
      finish = () => resolve({ data: 'csv' });
    });
    download.mockReturnValueOnce(pending);
    await click('Export CSV');
    expect(button('Export CSV')).toBeDisabled();
    expect(screen.getByText(csvError)).toBeVisible();
    await act(async () => finish());
    expect(save).toHaveBeenCalledOnce();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith('blob:audit');
    expect(screen.queryByText(csvError)).toBeNull();
    expect(screen.getByText(/retrying in 60s/)).toBeVisible();
  });

  async function expectNextRefresh(seconds: number) {
    const attempts = list.mock.calls.length;
    await advance(seconds * 1000 - 1);
    expect(list).toHaveBeenCalledTimes(attempts);
    await advance(1);
    expect(list).toHaveBeenCalledTimes(attempts + 1);
    expect(screen.getByText(csvError)).toBeVisible();
  }

  it('preserves refresh backoff, its cap and the reset after recovery', async () => {
    await failBoth();
    for (const seconds of [60, 120, 240, 300]) {
      expect(screen.getByText(`Refresh failed — retrying in ${seconds}s`)).toBeVisible();
      await expectNextRefresh(seconds);
    }
    expect(screen.getByText(/retrying in 300s/)).toBeVisible();
    list.mockResolvedValue(emptyList);
    await expectNextRefresh(300);
    expect(screen.queryByText(/Refresh failed/)).toBeNull();
    await expectNextRefresh(30);
    expect(download).toHaveBeenCalledOnce();
  });
});
