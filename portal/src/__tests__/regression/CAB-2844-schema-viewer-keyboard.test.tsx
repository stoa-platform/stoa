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

describe('regression/schema-viewer-nested-required', () => {
  const address = {
    type: 'object',
    properties: { city: { type: 'string' }, region: { type: 'string' } },
    required: ['city'],
  };

  it('honors required fields in nested objects', () => {
    render(<SchemaViewer schema={{ type: 'object', properties: { address } }} />);

    expect(screen.getByText('city').parentElement).toHaveTextContent('required');
    expect(screen.getByText('region').parentElement).toHaveTextContent('optional');
  });

  it('honors required fields in array item objects', () => {
    const addresses = { type: 'array', items: address };
    render(<SchemaViewer schema={{ type: 'object', properties: { addresses } }} />);

    expect(screen.getByText('city').parentElement).toHaveTextContent('required');
    expect(screen.getByText('region').parentElement).toHaveTextContent('optional');
  });
});

describe('regression/schema-viewer-invalid-required', () => {
  const properties = { city: { type: 'string' } };

  it('ignores a boolean on a nested object', () => {
    const address = { type: 'object', properties, required: true as unknown as string[] };
    render(<SchemaViewer schema={{ type: 'object', properties: { address } }} />);
    expect(screen.getByText('city').parentElement).toHaveTextContent('optional');
  });

  it('does not match substrings on array items', () => {
    const items = { type: 'object', properties, required: 'cityCode' as unknown as string[] };
    const addresses = { type: 'array', items };
    render(<SchemaViewer schema={{ type: 'object', properties: { addresses } }} />);
    expect(screen.getByText('city').parentElement).toHaveTextContent('optional');
  });

  it.each([{ value: true }, { value: 'cityCode' }, { value: [false, null] }])(
    'ignores malformed root required metadata ($value)',
    ({ value }) => {
      const required = value as unknown as string[];
      render(<SchemaViewer schema={{ type: 'object', properties, required }} />);
      expect(screen.getByText('city').parentElement).toHaveTextContent('optional');
      expect(screen.getByText('1 property')).toBeVisible();
    }
  );
});
