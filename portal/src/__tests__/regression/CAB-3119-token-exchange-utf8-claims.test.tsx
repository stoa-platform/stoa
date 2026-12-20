// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { Buffer } from 'node:buffer';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { TokenExchangePanel } from '../../components/consumers/TokenExchangePanel';
import { consumersService } from '../../services/consumers';
import { renderWithProviders } from '../../test/helpers';
import { decodeJwtPayload } from '../../utils/jwt';

vi.mock('../../services/consumers', () => ({
  consumersService: { exchangeToken: vi.fn() },
}));

const claims = { sub: 'u1', name: 'Élodie', org: '東京' };

function tokenWithPayload(payload: string) {
  return `h.${Buffer.from(payload).toString('base64url')}.s`;
}

const token = tokenWithPayload(JSON.stringify(claims));

describe('regression/CAB-3119', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(consumersService.exchangeToken).mockResolvedValue({
      access_token: token,
      token_type: 'Bearer',
      expires_in: 300,
    });
  });

  it('decodes UTF-8 claims from an unpadded payload', () => {
    expect(decodeJwtPayload(token)).toEqual(claims);
  });

  it('handles both URL-safe base64 characters', () => {
    const payload = { name: '🌿🌿🌿' };
    expect(decodeJwtPayload(tokenWithPayload(JSON.stringify(payload)))).toEqual(payload);
  });

  it.each(['a.b', 'a.b.c.d', 'h.a.s', tokenWithPayload('not JSON'), tokenWithPayload('[]')])(
    'returns null for invalid input %s',
    (input) => {
      expect(decodeJwtPayload(input)).toBeNull();
    }
  );

  it('displays UTF-8 claims after exchanging a token', async () => {
    const user = userEvent.setup();
    renderWithProviders(
      <TokenExchangePanel tenantId="t1" consumerId="c1" consumerName="Test Consumer" />
    );

    await user.type(screen.getByPlaceholderText('Paste your access token here...'), 'subject');
    await user.click(screen.getByRole('button', { name: 'Exchange Token' }));

    const block = await screen.findByText(/"sub"/, { selector: 'pre' });
    expect(block).toHaveTextContent('Élodie');
    expect(block).toHaveTextContent('東京');
  });
});
