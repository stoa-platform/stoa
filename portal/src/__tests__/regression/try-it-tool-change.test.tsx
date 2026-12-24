// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { TryItForm } from '../../components/tools/TryItForm';
import { mcpClient } from '../../services/mcpClient';
import { toolsService } from '../../services/tools';
import { renderWithProviders } from '../../test/helpers';
import type { MCPInputSchema } from '../../types';

const schema: MCPInputSchema = { type: 'object', properties: { city: { type: 'string' } } };

describe('regression/try it tool change', () => {
  afterEach(() => vi.restoreAllMocks());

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

  it('passes the abort signal to the HTTP request', async () => {
    const post = vi.spyOn(mcpClient, 'post').mockResolvedValue({ data: {} });
    const { signal } = new AbortController();
    await toolsService.invokeTool('weather', { city: 'Paris' }, signal);

    expect(post).toHaveBeenCalledWith(
      '/mcp/v1/tools/weather/invoke',
      { arguments: { city: 'Paris' } },
      { signal }
    );
  });
});
