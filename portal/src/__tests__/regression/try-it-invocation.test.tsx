// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { renderWithProviders } from '../../test/helpers';
import type { MCPInputSchema } from '../../types';

const schema: MCPInputSchema = { type: 'object', properties: { city: { type: 'string' } } };
const invoke = () => fireEvent.click(screen.getByRole('button', { name: 'Invoke Tool' }));
const never = (_args: unknown, signal: AbortSignal) =>
  new Promise((_, reject) => signal.addEventListener('abort', () => reject(new Error('aborted'))));

describe('regression/try it invocation', () => {
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it('does not fabricate a response when no invocation is wired', () => {
    renderWithProviders(<TryItForm schema={schema} toolName="weather" />);

    expect(screen.getByRole('button', { name: 'Invoke Tool' })).toBeDisabled();
    expect(screen.getByText('Invocation is not available here.')).toBeInTheDocument();
  });

  it('cancels a running invocation', async () => {
    renderWithProviders(<TryItForm schema={schema} toolName="weather" onInvoke={never} />);
    invoke();
    fireEvent.click(await screen.findByRole('button', { name: 'Cancel' }));

    expect(await screen.findByText(/You stopped waiting.*may still have run/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Invoke Tool' })).toBeEnabled();
  });

  it('gives up after 30 seconds, even if the tool ignores the signal', async () => {
    vi.useFakeTimers();
    const deaf = () => new Promise(() => undefined);
    renderWithProviders(<TryItForm schema={schema} toolName="weather" onInvoke={deaf} />);
    invoke();
    await act(() => vi.advanceTimersByTimeAsync(30_000));

    expect(
      screen.getByText(/No response after 30 seconds.*may still have run/)
    ).toBeInTheDocument();
  });

  it('reports an unusable schema instead of crashing', async () => {
    const onInvoke = vi.fn();
    const broken = { type: 'object', properties: { city: { type: 'nope' } } };
    renderWithProviders(
      <TryItForm schema={broken as never} toolName="weather" onInvoke={onInvoke} />
    );
    invoke();

    expect(await screen.findByText(/input schema is invalid/)).toBeInTheDocument();
    expect(onInvoke).not.toHaveBeenCalled();
  });

  it('still validates and invokes when the page CSP forbids eval', async () => {
    vi.stubGlobal('Function', function blocked() {
      throw new EvalError('unsafe-eval');
    });
    const onInvoke = vi.fn().mockResolvedValue({ ok: true });
    const strict: MCPInputSchema = { ...schema, required: ['city'] };
    renderWithProviders(<TryItForm schema={strict} toolName="weather" onInvoke={onInvoke} />);
    invoke();
    expect(await screen.findByText('This field is required')).toBeInTheDocument();
    expect(onInvoke).not.toHaveBeenCalled();

    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Paris' } });
    invoke();
    expect(await screen.findByText('Response')).toBeInTheDocument();
  });

  it('truncates a huge response', async () => {
    const onInvoke = () => Promise.resolve('a'.repeat(200_000));
    const { container } = renderWithProviders(
      <TryItForm schema={schema} toolName="weather" onInvoke={onInvoke} />
    );
    invoke();

    expect(await screen.findByText(/first 100,000 characters/)).toBeInTheDocument();
    expect(container.querySelector('pre')?.textContent).toHaveLength(100_000);
  });
});
