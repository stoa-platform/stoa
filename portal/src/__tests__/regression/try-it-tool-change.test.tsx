// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { toolsService } from '../../services/tools';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';
import type { MCPInputSchema } from '../../types';

const schema: MCPInputSchema = { type: 'object', properties: { city: { type: 'string' } } };

describe('regression/try it tool change', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => server.resetHandlers());
  afterAll(() => server.close());

  it('stops the invocation and forgets its result when the tool changes', async () => {
    let answer: (value: unknown) => void = () => undefined;
    const slow = vi.fn(
      (_args: unknown, _signal: AbortSignal) => new Promise((resolve) => (answer = resolve))
    );
    const { rerender } = renderWithProviders(
      <TryItForm schema={schema} toolName="weather" onInvoke={slow} />
    );
    fireEvent.change(screen.getByRole('textbox'), { target: { value: 'Paris' } });
    fireEvent.click(screen.getByRole('button', { name: 'Invoke Tool' }));
    await screen.findByRole('button', { name: 'Cancel' });

    rerender(<TryItForm schema={schema} toolName="news" onInvoke={slow} />);
    expect(slow.mock.calls[0][1].aborted).toBe(true);
    await act(async () => answer('late'));

    expect(screen.queryByText('Response')).not.toBeInTheDocument();
    expect(screen.getByRole('textbox')).toHaveValue('');
    expect(screen.getByRole('button', { name: 'Invoke Tool' })).toBeEnabled();
  });

  it('calls the invocation route of the gateway and reads its answer', async () => {
    let body: unknown;
    server.use(
      http.post('*/mcp/v1/tools/invoke', async ({ request }) => {
        body = await request.json();
        return HttpResponse.json({ content: [{ type: 'text', text: '21 degrees' }] });
      })
    );
    const answer = await toolsService.invokeTool('weather', { city: 'Paris' });

    expect(body).toEqual({ tool: 'weather', arguments: { city: 'Paris' } });
    expect(answer.content[0].text).toBe('21 degrees');
  });

  it('aborts the HTTP request with the signal', async () => {
    let received: () => void;
    const started = new Promise<void>((resolve) => (received = resolve));
    const abortRequest = vi.spyOn(XMLHttpRequest.prototype, 'abort');
    server.use(
      http.post('*/mcp/v1/tools/invoke', () => {
        received();
        return new Promise<never>(() => undefined);
      })
    );
    const controller = new AbortController();
    const answer = toolsService.invokeTool('weather', {}, controller.signal);
    const outcome = expect(answer).rejects.toMatchObject({ code: 'ERR_CANCELED' });
    await started;
    expect(abortRequest).not.toHaveBeenCalled();
    controller.abort();

    await outcome;
    expect(abortRequest).toHaveBeenCalledOnce();
    abortRequest.mockRestore();
  });
});
