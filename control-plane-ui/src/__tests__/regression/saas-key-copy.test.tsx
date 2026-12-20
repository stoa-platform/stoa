// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { ToastProvider } from '@stoa/shared/components/Toast';
import { fireEvent, screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { SaasApiKeysList } from '../../pages/SaasApiKeys/SaasApiKeysList';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';

const originalClipboard = navigator.clipboard;
const value = ['demo', 'val', '01'].join('-');

async function revealKey(clipboard: Partial<Clipboard> | undefined) {
  Object.assign(navigator, { clipboard });
  renderWithProviders(
    <ToastProvider>
      <SaasApiKeysList />
    </ToastProvider>
  );
  const [create] = await screen.findAllByRole('button', { name: 'Create Key' });
  fireEvent.click(create);
  const name = screen.getByRole<HTMLInputElement>('textbox', { name: /Name/ });
  fireEvent.change(name, { target: { value: 'Demo' } });
  fireEvent.submit(name.form!);

  const dialog = await screen.findByRole('dialog', { name: 'API Key Created' });
  return within(dialog).getByRole('button', { name: 'Copy to clipboard' });
}

async function expectManualCopy() {
  const alert = await screen.findByRole('alert');
  expect(alert).toHaveTextContent('Copy failed');
  expect(alert).toHaveTextContent('Select and copy the key manually.');
  expect(alert).not.toHaveTextContent(value);
  expect(screen.queryByText('Copied!')).not.toBeInTheDocument();
  const dialog = screen.getByRole('dialog', { name: 'API Key Created' });
  const key = within(dialog).getByText(value);
  expect(key).toBeVisible();
  expect(key).toHaveClass('select-all');
}

describe('SaasApiKeysList clipboard', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    const session = createAuthMock('tenant-admin');
    vi.spyOn(auth, 'useAuth').mockReturnValue(session);
    const base = `${config.api.baseUrl}/v1/tenants/${session.user.tenant_id}`;
    const emptyList = () => HttpResponse.json({ items: [], total: 0 });
    server.use(
      http.get(`${base}/backend-apis`, emptyList),
      http.get(`${base}/saas-keys`, emptyList),
      http.post(`${base}/saas-keys`, () =>
        HttpResponse.json({ id: '01', name: 'Demo', key: value, key_prefix: 'demo' })
      )
    );
  });
  afterEach(() => {
    Object.assign(navigator, { clipboard: originalClipboard });
    server.resetHandlers();
    vi.restoreAllMocks();
  });
  afterAll(() => server.close());

  it('handles rejected clipboard writes', async () => {
    const writeText = vi.fn().mockRejectedValue(new DOMException(value, 'NotAllowedError'));
    fireEvent.click(await revealKey({ writeText }));
    await expectManualCopy();
    expect(writeText).toHaveBeenCalledWith(value);
  });

  it('handles unavailable clipboard', async () => {
    fireEvent.click(await revealKey(undefined));
    await expectManualCopy();
  });

  it('copies the revealed key successfully', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    const copy = await revealKey({ writeText });
    fireEvent.click(copy);
    expect(await screen.findByRole('alert')).toHaveTextContent('API key copied to clipboard');
    expect(writeText).toHaveBeenCalledWith(value);
    expect(copy.querySelector('.lucide-check')).toBeInTheDocument();
  });
});
