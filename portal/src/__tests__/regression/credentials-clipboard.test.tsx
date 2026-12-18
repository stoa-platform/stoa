// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CredentialsViewer } from '../../components/apps/CredentialsViewer';
import { renderWithProviders } from '../../test/helpers';

const sampleClientId = ['client', 'id', 'demo'].join('-');
const sampleCredentialValue = ['demo', 'val', '123'].join('-');
const writeText = vi.fn<(value: string) => Promise<void>>();

function deferNextWrite() {
  let finishWrite!: () => void;
  const pending = new Promise<void>((resolve) => {
    finishWrite = resolve;
  });
  writeText.mockReturnValueOnce(pending);
  return finishWrite;
}

function expectMasked() {
  expect(screen.getByTitle('Show secret')).toBeInTheDocument();
  expect(screen.queryByText(sampleCredentialValue)).not.toBeInTheDocument();
}

describe('regression/credentials clipboard', () => {
  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    renderWithProviders(
      <CredentialsViewer clientId={sampleClientId} clientSecret={sampleCredentialValue} />
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it.each([undefined, {}])('handles unavailable clipboard support (%j)', async (clipboard) => {
    vi.stubGlobal('navigator', { clipboard });
    fireEvent.click(screen.getByTitle('Copy Client ID'));

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not copy to clipboard.');
    expect(document.querySelector('.lucide-check')).toBeNull();
    expectMasked();
  });

  it.each([
    ['Copy Client ID', sampleClientId],
    ['Copy Client Secret', sampleCredentialValue],
  ])('handles rejection and waits for a successful retry on %s', async (title, value) => {
    const button = screen.getByTitle(title);
    writeText.mockRejectedValueOnce(new Error('Write denied'));
    fireEvent.click(button);

    expect(await screen.findByRole('alert')).toHaveTextContent(/^Could not copy to clipboard\.$/);
    expect(writeText).toHaveBeenCalledWith(value);
    expect(document.querySelector('.lucide-check')).toBeNull();
    expectMasked();

    const finishWrite = deferNextWrite();
    fireEvent.click(button);
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(document.querySelector('.lucide-check')).toBeNull();

    await act(async () => finishWrite());
    expect(writeText).toHaveBeenNthCalledWith(2, value);
    expect(button.querySelector('.lucide-check')).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expectMasked();
  });

  it('clears a previous success when the next copy fails', async () => {
    const idButton = screen.getByTitle('Copy Client ID');
    fireEvent.click(idButton);
    await waitFor(() => expect(idButton.querySelector('.lucide-check')).toBeInTheDocument());

    writeText.mockRejectedValueOnce(new Error('Write denied'));
    fireEvent.click(screen.getByTitle('Copy Client Secret'));
    expect(document.querySelector('.lucide-check')).toBeNull();
    expect(await screen.findByRole('alert')).toBeInTheDocument();
    expectMasked();
  });

  it('ignores a late success after a newer copy fails', async () => {
    const finishWrite = deferNextWrite();
    fireEvent.click(screen.getByTitle('Copy Client ID'));
    writeText.mockRejectedValueOnce(new Error('Write denied'));
    fireEvent.click(screen.getByTitle('Copy Client Secret'));
    expect(await screen.findByRole('alert')).toBeInTheDocument();

    await act(async () => finishWrite());
    expect(screen.getByRole('alert')).toBeInTheDocument();
    expect(document.querySelector('.lucide-check')).toBeNull();
    expectMasked();
  });
});
