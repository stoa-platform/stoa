// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { renderWithProviders } from '../../test/helpers';

describe('regression/try-it-json-draft', () => {
  it('preserves an incomplete draft and invokes the tool only with the corrected object', async () => {
    const user = userEvent.setup();
    const onInvoke = vi.fn().mockResolvedValue(null);
    renderWithProviders(
      <TryItForm
        toolName="example"
        schema={{ type: 'object', properties: { data: { type: 'object' } } }}
        onInvoke={onInvoke}
      />
    );

    const input = screen.getByRole('textbox', { name: /data/ });
    const invoke = screen.getByRole('button', { name: 'Invoke Tool' });
    fireEvent.change(input, { target: { value: '{"n":1}' } });
    fireEvent.change(input, { target: { value: '{"n":' } });
    await user.click(invoke);

    expect(onInvoke).not.toHaveBeenCalled();
    expect(input).toHaveValue('{"n":');
    expect(screen.getByRole('alert')).toHaveTextContent('Invalid JSON');

    fireEvent.change(input, { target: { value: '{"n":2}' } });
    await user.click(invoke);

    expect(onInvoke).toHaveBeenCalledTimes(1);
    expect(onInvoke).toHaveBeenCalledWith({ data: { n: 2 } }, expect.any(AbortSignal));
  });
});
