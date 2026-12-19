// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, fireEvent, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { QuickStartGuide } from '../../components/tools/QuickStartGuide';
import { renderWithProviders } from '../../test/helpers';
import type { MCPTool } from '../../types';

const tool: MCPTool = {
  name: 'get_weather',
  description: 'Get the weather',
  inputSchema: { type: 'object', properties: {} },
};
const originalClipboard = navigator.clipboard;

function renderGuide(clipboard: Partial<Clipboard> | undefined) {
  Object.assign(navigator, { clipboard });
  renderWithProviders(<QuickStartGuide tool={tool} />);
  return screen.getByRole('button', { name: 'Copy to clipboard' });
}

async function clickCopy(button: HTMLElement) {
  await act(async () => {
    fireEvent.click(button);
  });
}

describe('regression/QuickStartGuide clipboard', () => {
  afterEach(() => {
    Object.assign(navigator, { clipboard: originalClipboard });
    vi.useRealTimers();
  });

  it.each([
    ['the clipboard is unavailable', undefined],
    ['writeText is unavailable', {}],
  ] as const)('shows an alert without indicating success when %s', (_, clipboard) => {
    const button = renderGuide(clipboard);
    fireEvent.click(button);

    expect(screen.getByRole('alert')).toHaveTextContent(/copy.*manually/i);
    expect(button).toHaveAccessibleName('Copy to clipboard');
  });

  it('clears a previous success when the next write is rejected', async () => {
    vi.useFakeTimers();
    const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error());
    const button = renderGuide({ writeText });
    await clickCopy(button);
    expect(button).toHaveAccessibleName('Copied!');

    await clickCopy(button);
    expect(screen.getByRole('alert')).toHaveTextContent(/copy.*manually/i);
    expect(button).toHaveAccessibleName('Copy to clipboard');
    act(() => {
      vi.advanceTimersByTime(2000);
    });
    expect(screen.getByRole('alert')).toBeVisible();
  });

  it('clears the alert on a successful retry and shows success for two seconds', async () => {
    vi.useFakeTimers();
    const writeText = vi.fn().mockRejectedValueOnce(new Error()).mockResolvedValueOnce(undefined);
    const button = renderGuide({ writeText });
    await clickCopy(button);
    expect(screen.getByRole('alert')).toBeVisible();
    expect(button).toHaveAccessibleName('Copy to clipboard');

    await clickCopy(button);
    expect(writeText).toHaveBeenNthCalledWith(2, expect.stringContaining(tool.name));
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(button).toHaveAccessibleName('Copied!');

    act(() => {
      vi.advanceTimersByTime(1999);
    });
    expect(button).toHaveAccessibleName('Copied!');
    act(() => {
      vi.advanceTimersByTime(1);
    });
    expect(button).toHaveAccessibleName('Copy to clipboard');
  });
});
