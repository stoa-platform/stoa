// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { renderWithProviders } from '../../test/helpers';

describe('regression/try-it-json-reset', () => {
  it('clears the JSON draft and its validation error on reset', () => {
    renderWithProviders(
      <TryItForm
        toolName="example"
        schema={{ type: 'object', properties: { data: { type: 'object' } } }}
      />
    );

    const input = screen.getByRole('textbox', { name: /data/ });
    fireEvent.change(input, { target: { value: '{' } });
    expect(screen.getByRole('alert')).toHaveTextContent('Invalid JSON');

    fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
    expect(input).toHaveValue('');
    expect(screen.queryByText('Invalid JSON')).not.toBeInTheDocument();
  });
});
