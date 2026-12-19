// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ResponseViewer } from '../../components/testing/ResponseViewer';
import { renderWithProviders } from '../../test/helpers';

const response = {
  status: 200,
  statusText: 'OK',
  headers: {},
  body: { message: 'Hello' },
  timing: { total: 25 },
};
const body = JSON.stringify(response.body, null, 2);

describe('regression/response-viewer-copy', () => {
  const execCommand = vi.fn<typeof document.execCommand>();
  let user: ReturnType<typeof userEvent.setup>;

  beforeEach(() => {
    user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockRejectedValue(new Error('Copy unavailable'));
    document.execCommand = execCommand.mockReset();
    renderWithProviders(<ResponseViewer response={response} />);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    Reflect.deleteProperty(document, 'execCommand');
    document.querySelector('textarea')?.remove();
  });

  it('reports a false fallback result and clears the alert on a successful retry', async () => {
    execCommand.mockReturnValueOnce(false).mockReturnValueOnce(true);
    await user.click(screen.getByRole('button', { name: 'Copy' }));

    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(screen.queryByText('Copied!')).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/could not copy/i);
    expect(document.querySelector('textarea')).toBeNull();

    await user.click(screen.getByRole('button', { name: 'Copy' }));
    expect(screen.getByRole('button', { name: 'Copied!' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });

  it('removes the temporary textarea and reports failure when the fallback throws', async () => {
    execCommand.mockImplementation(() => {
      throw new Error('Copy failed');
    });
    await user.click(screen.getByRole('button', { name: 'Copy' }));

    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(document.querySelector('textarea')).toBeNull();
    expect(screen.queryByText('Copied!')).not.toBeInTheDocument();
    expect(screen.getByRole('alert')).toHaveTextContent(/could not copy/i);
  });

  it('confirms a successful fallback and removes the temporary textarea', async () => {
    execCommand.mockImplementation(() => document.querySelector('textarea')?.value === body);
    await user.click(screen.getByRole('button', { name: 'Copy' }));

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(body);
    expect(execCommand).toHaveBeenCalledWith('copy');
    expect(screen.getByRole('button', { name: 'Copied!' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
    expect(document.querySelector('textarea')).toBeNull();
  });

  it('copies the formatted body with the native clipboard without using the fallback', async () => {
    vi.mocked(navigator.clipboard.writeText).mockResolvedValue(undefined);
    await user.click(screen.getByRole('button', { name: 'Copy' }));

    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(body);
    expect(execCommand).not.toHaveBeenCalled();
    expect(screen.getByRole('button', { name: 'Copied!' })).toBeInTheDocument();
    expect(screen.queryByRole('alert')).not.toBeInTheDocument();
  });
});
