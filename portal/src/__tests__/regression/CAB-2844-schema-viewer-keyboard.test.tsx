import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { SchemaViewer } from '../../components/tools/SchemaViewer';

describe('regression/CAB-2844', () => {
  it('collapses and expands a nested object with Enter', async () => {
    const user = userEvent.setup();
    render(
      <SchemaViewer
        schema={{
          type: 'object',
          properties: {
            address: {
              type: 'object',
              properties: { city: { type: 'string' } },
            },
          },
        }}
      />
    );

    const address = screen.getByRole('button', { name: /^address/i });
    address.focus();
    expect(address).toHaveFocus();
    expect(address).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('city')).toBeVisible();

    await user.keyboard('{Enter}');

    expect(address).toHaveAttribute('aria-expanded', 'false');
    expect(screen.queryByText('city')).not.toBeInTheDocument();

    await user.keyboard('{Enter}');

    expect(address).toHaveAttribute('aria-expanded', 'true');
    expect(screen.getByText('city')).toBeVisible();
  });
});
