// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { renderWithProviders } from '../../test/helpers';

describe('regression/try-it-falsy-response', () => {
  let user: ReturnType<typeof userEvent.setup>;

  beforeEach(() => {
    user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it.each([
    [false, 'false'],
    [0, '0'],
    ['', '""'],
  ])('copies the JSON response for %j', async (response, expected) => {
    renderWithProviders(
      <TryItForm
        toolName="example"
        schema={{ type: 'object', properties: { query: { type: 'string' } } }}
        onInvoke={async () => response}
      />
    );

    await user.click(screen.getByRole('button', { name: 'Invoke Tool' }));
    await user.click(await screen.findByRole('button', { name: 'Copy response' }));

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(expected);
    expect(screen.getByRole('button', { name: 'Copied response' })).toBeInTheDocument();
  });
});
