// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { ServiceAccountsPage } from '../../pages/service-accounts/ServiceAccountsPage';
import { renderWithProviders } from '../../test/helpers';

const account = { id: 'sa-1', client_id: 'demo-id', name: 'Demo account', enabled: true };
const regeneratedValue = ['sa', 'demo', 'value'].join('-');
const server = setupServer(
  http.get('*/v1/service-accounts', () => HttpResponse.json([account])),
  http.post('*/v1/service-accounts', () =>
    HttpResponse.json({ ...account, client_secret: regeneratedValue })
  ),
  http.post('*/v1/service-accounts/sa-1/regenerate-secret', () =>
    HttpResponse.json({ id: account.id, client_secret: regeneratedValue })
  )
);

function renderPage() {
  const user = userEvent.setup();
  const writeText = vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
  renderWithProviders(<ServiceAccountsPage />);
  return { user, writeText };
}

async function renderCard() {
  const { user, writeText } = renderPage();
  await user.click(await screen.findByRole('button', { name: 'Regenerate' }));
  const copySecret = await screen.findByRole('button', { name: 'Copy secret' });
  const copyId = screen.getByRole('button', { name: 'Copy client_id' });
  return { user, writeText, copyId, copySecret };
}

describe('regression/service-account-copy-feedback', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterAll(() => server.close());
  afterEach(() => {
    vi.restoreAllMocks();
    vi.useRealTimers();
  });

  it('shows copy feedback only on client id', async () => {
    const { user, writeText, copyId, copySecret } = await renderCard();
    await user.click(copyId);

    expect(writeText).toHaveBeenCalledWith(account.client_id);
    expect(copyId.querySelector('.lucide-check')).toBeVisible();
    expect(copySecret.querySelector('.lucide-check')).toBeNull();
  });

  it('shows copy feedback only on regenerated secret', async () => {
    const { user, writeText, copyId, copySecret } = await renderCard();
    await user.click(copyId);
    await user.click(copySecret);

    expect(writeText).toHaveBeenLastCalledWith(regeneratedValue);
    expect(copySecret.querySelector('.lucide-check')).toBeVisible();
    expect(copyId.querySelector('.lucide-check')).toBeNull();
  });

  it('handles clipboard rejection without false success', async () => {
    const { user, writeText, copyId, copySecret } = await renderCard();
    await user.click(copyId);
    writeText.mockRejectedValueOnce(new Error(regeneratedValue));
    await user.click(copySecret);

    const alert = screen.getByRole('alert');
    expect(alert).toBeVisible();
    expect(alert).toHaveTextContent(/could not copy/i);
    expect(alert).not.toHaveTextContent(regeneratedValue);
    expect(copyId.querySelector('.lucide-check')).toBeNull();
    expect(copySecret.querySelector('.lucide-check')).toBeNull();
  });

  it('reports clipboard rejection after service account creation', async () => {
    const { user, writeText } = renderPage();
    writeText.mockRejectedValueOnce(new Error(regeneratedValue));
    await user.click(screen.getByRole('button', { name: 'Create Service Account' }));
    await user.type(await screen.findByRole('textbox', { name: /name/i }), account.name);
    await user.click(screen.getByRole('button', { name: 'Create' }));
    const copy = await screen.findByRole('button', { name: 'Copy Credentials' });
    await user.click(copy);

    const alert = screen.getByRole('alert');
    expect(alert).toBeVisible();
    expect(alert).toHaveTextContent(/could not copy/i);
    expect(alert).not.toHaveTextContent(regeneratedValue);
    expect(screen.queryByText('Copied!')).toBeNull();

    await user.click(copy);
    expect(writeText).toHaveBeenCalledTimes(2);
    expect(screen.getByText('Copied!')).toBeVisible();
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('clears copy feedback after two seconds', async () => {
    const { copyId, copySecret } = await renderCard();
    vi.useFakeTimers();
    await act(async () => {
      fireEvent.click(copySecret);
    });
    await act(async () => {
      vi.advanceTimersByTime(1000);
      fireEvent.click(copyId);
    });

    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(copyId.querySelector('.lucide-check')).toBeVisible();
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(copyId.querySelector('.lucide-check')).toBeNull();
  });
});
