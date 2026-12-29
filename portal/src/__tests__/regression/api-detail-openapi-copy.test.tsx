// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { APIDetail } from '../../pages/apis/APIDetail';
import { mockAPI, renderWithProviders } from '../../test/helpers';

const spec = {
  openapi: '3.0.0',
  info: { title: 'Payment API', version: '2.1.0' },
  paths: {},
};

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => ({ hasScope: () => false }) }));
vi.mock('../../hooks/useAPIs', () => ({
  useAPI: () => ({ data: mockAPI() }),
  useOpenAPISpec: () => ({ data: spec }),
}));

vi.mock('../../components/consumers/SubscribeWithPlanModal', () => ({
  SubscribeWithPlanModal: () => null,
}));

describe('APIDetail OpenAPI copy', () => {
  const writeText = vi.fn<(text: string) => Promise<void>>();
  const originalClipboard = Object.getOwnPropertyDescriptor(navigator, 'clipboard');

  beforeEach(() => {
    vi.useFakeTimers();
    writeText.mockReset().mockResolvedValue(undefined);
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } });
    renderWithProviders(<APIDetail />);
    fireEvent.click(screen.getByRole('button', { name: 'OpenAPI Spec' }));
  });

  afterEach(() => {
    vi.useRealTimers();
    if (originalClipboard) {
      Object.defineProperty(navigator, 'clipboard', originalClipboard);
    } else {
      Reflect.deleteProperty(navigator, 'clipboard');
    }
  });

  async function copy() {
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: /^(Copy|Copied!)$/ }));
    });
  }

  it('shows an error when OpenAPI clipboard access is denied', async () => {
    await copy();
    expect(screen.getByRole('button', { name: 'Copied!' })).toBeVisible();

    writeText.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    await copy();

    expect(screen.getByRole('alert')).toHaveTextContent(/could not copy/i);
    expect(screen.getByRole('button', { name: 'Copy' })).toBeVisible();
  });

  it('handles an unavailable clipboard API', async () => {
    Object.defineProperty(navigator, 'clipboard', { value: undefined });
    await copy();

    expect(screen.getByRole('alert')).toHaveTextContent(/could not copy/i);
    expect(screen.getByRole('button', { name: 'Copy' })).toBeVisible();
  });

  it('clears the clipboard error after a successful retry', async () => {
    writeText.mockRejectedValueOnce(new TypeError('Clipboard unavailable'));
    await copy();
    expect(screen.getByRole('alert')).toBeVisible();

    await copy();
    expect(writeText).toHaveBeenLastCalledWith(JSON.stringify(spec, null, 2));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Copied!' })).toBeVisible();

    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(screen.getByRole('button', { name: 'Copied!' })).toBeVisible();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(screen.getByRole('button', { name: 'Copy' })).toBeVisible();
  });
});
