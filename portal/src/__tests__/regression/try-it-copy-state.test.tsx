// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { renderWithProviders } from '../../test/helpers';

const writeText = vi.fn();
const click = (name: string) => fireEvent.click(screen.getByRole('button', { name }));

async function renderResponse(response: unknown = { ok: true }) {
  renderWithProviders(
    <TryItForm
      schema={{ type: 'object', properties: { city: { type: 'string' } } }}
      toolName="weather"
      onInvoke={() => Promise.resolve(response)}
    />
  );
  click('Invoke Tool');
  await screen.findByRole('button', { name: 'Copy response' });
}

describe('regression/try it copy state', () => {
  beforeEach(() => {
    writeText.mockReset().mockRejectedValue(new Error('denied'));
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    vi.spyOn(console, 'error').mockImplementation(() => undefined);
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  it('clears a copy failure on a new invocation', async () => {
    await renderResponse();
    click('Copy response');
    expect(await screen.findByText(/Could not copy/)).toBeInTheDocument();

    click('Invoke Tool');
    await screen.findByRole('button', { name: 'Copy response' });
    expect(screen.queryByText(/Could not copy/)).not.toBeInTheDocument();
  });

  it('clears the copy failure and the response on a reset', async () => {
    await renderResponse('a'.repeat(200_000));
    click('Copy response');
    expect(await screen.findByText(/Could not copy/)).toBeInTheDocument();

    click('Reset');
    expect(screen.queryByText(/Could not copy/)).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Cop(y|ied) response/ })).not.toBeInTheDocument();
  });

  it('ignores a copy that fails after a reset', async () => {
    let fail: (reason: Error) => void = () => undefined;
    writeText.mockReturnValue(new Promise((_, reject) => (fail = reject)));
    await renderResponse();
    click('Copy response');
    click('Reset');
    await act(async () => fail(new Error('denied')));
    click('Invoke Tool');
    await screen.findByRole('button', { name: 'Copy response' });

    expect(screen.queryByText(/Could not copy/)).not.toBeInTheDocument();
  });

  it('clears the copied state on a new invocation', async () => {
    writeText.mockResolvedValue(undefined);
    await renderResponse();
    click('Copy response');
    await screen.findByRole('button', { name: 'Copied response' });

    click('Invoke Tool');
    expect(await screen.findByRole('button', { name: 'Copy response' })).toBeInTheDocument();
  });

  it('ignores a copy that fails after a new invocation', async () => {
    let fail: (reason: Error) => void = () => undefined;
    writeText.mockReturnValue(new Promise((_, reject) => (fail = reject)));
    await renderResponse();
    click('Copy response');
    click('Invoke Tool');
    await screen.findByRole('button', { name: 'Copy response' });
    await act(async () => fail(new Error('denied')));

    expect(screen.queryByText(/Could not copy/)).not.toBeInTheDocument();
  });

  it('keeps the truncation warning next to a copy failure', async () => {
    await renderResponse('a'.repeat(200_000));
    click('Copy response');

    expect(await screen.findByText(/Could not copy/)).toBeInTheDocument();
    expect(screen.getByText(/first 100,000 characters/)).toBeInTheDocument();
    expect(screen.getByText(/Only the part shown/)).toBeInTheDocument();
    expect(screen.queryByText(/Select the text/)).not.toBeInTheDocument();
  });
});
