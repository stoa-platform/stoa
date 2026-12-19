// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiKeyRevealDialog } from '../../pages/FederationAccounts/ApiKeyRevealDialog';
import { renderWithProviders } from '../../test/helpers';

const apiKey = ['test', 'key'].join('-');
const originalClipboard = navigator.clipboard;

function renderDialog(clipboard: Partial<Clipboard> | undefined) {
  Object.assign(navigator, { clipboard });
  const onClose = vi.fn();
  renderWithProviders(<ApiKeyRevealDialog apiKey={apiKey} name="Partner" onClose={onClose} />);
  return { copyButton: screen.getByRole('button', { name: 'Copy to clipboard' }), onClose };
}

describe('regression/ApiKeyRevealDialog clipboard', () => {
  afterEach(() => {
    Object.assign(navigator, { clipboard: originalClipboard });
  });

  it.each([
    ['the write is rejected', { writeText: vi.fn().mockRejectedValue(new Error('Denied')) }],
    ['the clipboard is unavailable', undefined],
    ['writeText is unavailable', {}],
  ] as const)('keeps the key available for manual copying when %s', async (_, clipboard) => {
    const { copyButton, onClose } = renderDialog(clipboard);
    fireEvent.click(copyButton);

    expect(await screen.findByRole('alert')).toHaveTextContent(/copy.*manually/i);
    expect(screen.getByText(apiKey)).toBeVisible();
    expect(copyButton.querySelector('.lucide-check')).not.toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });

  it('clears the alert on retry and shows the check only after the write succeeds', async () => {
    let finishWrite!: () => void;
    const pendingWrite = new Promise<void>((resolve) => {
      finishWrite = resolve;
    });
    const writeText = vi
      .fn()
      .mockRejectedValueOnce(new Error('Denied'))
      .mockReturnValueOnce(pendingWrite);
    const { copyButton, onClose } = renderDialog({ writeText });
    fireEvent.click(copyButton);
    expect(await screen.findByRole('alert')).toBeVisible();

    fireEvent.click(copyButton);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(copyButton.querySelector('.lucide-check')).not.toBeInTheDocument();

    await act(async () => finishWrite());
    expect(writeText).toHaveBeenNthCalledWith(2, apiKey);
    expect(copyButton.querySelector('.lucide-check')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
  });
});
