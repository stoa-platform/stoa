// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { renderWithProviders } from '../../test/helpers';

const onInvoke = vi.fn();
const field = (property: unknown, required = false) => ({
  type: 'object',
  properties: { data: property },
  required: required ? ['data'] : [],
});
const address = {
  type: 'object',
  properties: { city: { type: 'string', minLength: 1 }, zip: { type: 'integer' } },
  required: ['city'],
};

function submit(schema: unknown, input?: string) {
  renderWithProviders(
    <TryItForm schema={schema as never} toolName="weather" onInvoke={onInvoke} />
  );
  if (input !== undefined) {
    fireEvent.change(screen.getByRole('textbox'), { target: { value: input } });
  }
  fireEvent.click(screen.getByRole('button', { name: 'Invoke Tool' }));
}

describe('regression/try it under a CSP without unsafe-eval', () => {
  beforeEach(() => {
    onInvoke.mockReset().mockResolvedValue({ ok: true });
    vi.stubGlobal('Function', function blocked() {
      throw new EvalError('unsafe-eval');
    });
  });
  afterEach(() => vi.unstubAllGlobals());

  it.each([
    ['unknown type', field({ type: 'nope' })],
    ['unknown nested type', field({ type: 'object', properties: { a: { type: 'nope' } } })],
    ['unknown item type', field({ type: 'array', items: { type: 'nope' } })],
    ['invalid pattern', field({ type: 'string', pattern: '[' })],
    ['malformed required', { ...field({ type: 'string' }), required: 'data' }],
    ['duplicate required', { ...field({ type: 'string' }), required: ['data', 'data'] }],
    ['duplicate type', field({ type: ['string', 'string'] })],
  ])('refuses an invalid schema: %s', async (_name, schema) => {
    submit(schema);
    expect(await screen.findByText(/input schema is invalid/)).toBeInTheDocument();
    expect(onInvoke).not.toHaveBeenCalled();
  });

  it('refuses a schema rule it cannot enforce', async () => {
    submit(field({ $ref: '#/$defs/Address' }), 'x');
    expect(await screen.findByText(/unsupported rule "\$ref"/)).toBeInTheDocument();
    expect(onInvoke).not.toHaveBeenCalled();
  });

  const list = (items: unknown) => ({
    type: 'object',
    properties: { l: { type: 'array', items } },
  });
  it.each([
    ['missing nested required property', address, '{}', /city: This field is required/],
    ['array for an object', { type: 'object' }, '[]', /Must be of type object/],
    ['null for an object', { type: 'object' }, 'null', /Must be of type object/],
    ['scalar for an object', { type: 'object' }, '1', /Must be of type object/],
    ['wrong nested type', address, '{"city":{}}', /city: Must be of type string/],
    ['empty nested string', address, '{"city":""}', /city: Minimum length is 1/],
    ['nested decimal', address, '{"city":"Paris","zip":1.5}', /zip: Must be of type integer/],
    ['invalid array item', list(address), '{"l":[{"city":"a"},{}]}', /l\.1\.city: This field/],
    [
      'additional property',
      { ...address, additionalProperties: false },
      '{"city":"Paris","x":1}',
      /x: Unknown property/,
    ],
    ['invalid format', { type: 'string', format: 'date' }, '2026-02-30', /Must match format: date/],
    [
      'no matching branch',
      { anyOf: [{ type: 'integer' }, { type: 'null' }] },
      'a',
      /allowed forms/,
    ],
    [
      'outer rule on a converted value',
      { minimum: 10, anyOf: [{ type: 'integer' }, { type: 'null' }] },
      '5',
      /Minimum value is 10/,
    ],
    [
      'second rule on a converted value',
      { allOf: [{ maximum: 3 }, { type: 'integer' }] },
      '5',
      /Maximum value is 3/,
    ],
    ['decimal step', { anyOf: [{ type: 'number', multipleOf: 0.1 }] }, '0.35', /allowed forms/],
    [
      'tiny value for a step',
      { allOf: [{ type: 'number', multipleOf: 1 }] },
      '1e-16',
      /Must be a multiple of 1/,
    ],
    [
      'wrong value before type',
      { allOf: [{ const: 5 }, { type: 'integer' }] },
      '6',
      /Must be equal to 5/,
    ],
  ])('rejects invalid input: %s', async (_name, property, input, message) => {
    submit(field(property), input);
    expect(await screen.findByText(message)).toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveAttribute('aria-invalid', 'true');
    expect(onInvoke).not.toHaveBeenCalled();
  });

  it.each([
    ['nested object', address, '{"city":"Paris","zip":75001}', { city: 'Paris', zip: 75001 }],
    ['format', { type: 'string', format: 'email' }, 'a@b.co', 'a@b.co'],
    ['optional integer', { anyOf: [{ type: 'integer' }, { type: 'null' }] }, '5', 5],
    ['decimal step', { anyOf: [{ type: 'number', multipleOf: 0.1 }] }, '0.3', 0.3],
    ['zero step', { allOf: [{ type: 'number', multipleOf: 3 }] }, '0', 0],
    ['value before type', { allOf: [{ const: 5 }, { type: 'integer' }] }, '5', 5],
    ['type before value', { allOf: [{ type: 'integer' }, { const: 5 }] }, '5', 5],
    [
      'outer rule on a converted value',
      { minimum: 10, anyOf: [{ type: 'integer' }, { type: 'null' }] },
      '12',
      12,
    ],
    ['one of', { oneOf: [{ type: 'integer' }, { type: 'string' }] }, '5', '5'],
  ])('invokes with valid input: %s', async (_name, property, input, expected) => {
    submit(field(property, true), input);
    await waitFor(() =>
      expect(onInvoke).toHaveBeenCalledWith({ data: expected }, expect.any(AbortSignal))
    );
  });

  it('converts the text of array items to the declared type', async () => {
    renderWithProviders(
      <TryItForm
        schema={field({ type: 'array', items: { type: 'integer' } }) as never}
        toolName="weather"
        onInvoke={onInvoke}
      />
    );
    fireEvent.click(screen.getByRole('button', { name: 'Add item' }));
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'a' } });
    fireEvent.click(screen.getByRole('button', { name: 'Invoke Tool' }));
    expect(await screen.findByText(/0: Must be of type integer/)).toBeInTheDocument();
    expect(onInvoke).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('textbox'), { target: { value: '7' } });
    fireEvent.click(screen.getByRole('button', { name: 'Invoke Tool' }));
    await waitFor(() =>
      expect(onInvoke).toHaveBeenCalledWith({ data: [7] }, expect.any(AbortSignal))
    );
  });
});
