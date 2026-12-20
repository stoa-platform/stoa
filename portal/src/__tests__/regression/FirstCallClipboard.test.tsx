// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { createInstance } from 'i18next';
import { I18nextProvider } from 'react-i18next';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import common from '../../../public/locales/en/common.json';
import onboarding from '../../../public/locales/en/onboarding.json';
import { FirstCall } from '../../components/onboarding/steps/FirstCall';
import { mockApplication, renderWithProviders } from '../../test/helpers';

describe('regression/FirstCall clipboard', () => {
  const i18n = createInstance();
  const writeText = vi.fn<(text: string) => Promise<void>>();
  const app = mockApplication({ client_secret: ['sample', 'value'].join('-') });

  beforeAll(async () => {
    await i18n.init({ lng: 'en', resources: { en: { common, onboarding } } });
  });

  beforeEach(() => {
    writeText.mockReset().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    renderWithProviders(
      <I18nextProvider i18n={i18n}>
        <FirstCall app={app} selectedApi={null} useCase="rest-api" onFinish={vi.fn()} />
      </I18nextProvider>
    );
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('clears the previous copy confirmation when copying the secret is denied', async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));
    await screen.findByRole('button', { name: 'Copied' });

    writeText.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    fireEvent.click(screen.getByRole('button', { name: 'Copy secret' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(common.common.error);
    expect(writeText).toHaveBeenLastCalledWith(app.client_secret);
    expect(screen.getByRole('button', { name: 'Copy' })).toBeInTheDocument();
  });

  it('shows an alert when the clipboard is unavailable', async () => {
    vi.stubGlobal('navigator', { clipboard: undefined });
    fireEvent.click(screen.getByRole('button', { name: 'Copy' }));

    expect(await screen.findByRole('alert')).toHaveTextContent(common.common.error);
    expect(screen.queryByRole('button', { name: 'Copied' })).not.toBeInTheDocument();
  });

  it('clears the alert and confirms a successful retry', async () => {
    writeText.mockRejectedValueOnce(new DOMException('Denied', 'NotAllowedError'));
    const copy = screen.getByRole('button', { name: 'Copy' });
    fireEvent.click(copy);
    await screen.findByRole('alert');

    fireEvent.click(copy);

    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(writeText).toHaveBeenCalledTimes(2);
  });
});
