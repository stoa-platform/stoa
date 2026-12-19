// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ResponseViewer } from '../../components/testing/ResponseViewer';
import { renderWithProviders } from '../../test/helpers';

const rawBody = '{"id":9007199254740993}';
const response = {
  status: 200,
  statusText: 'OK',
  headers: {},
  body: JSON.parse(rawBody),
  rawBody,
  timing: { total: 25 },
};

describe('regression/response-viewer-raw-copy', () => {
  let user: ReturnType<typeof userEvent.setup>;
  let textareaValue: string | undefined;

  beforeEach(() => {
    user = userEvent.setup();
    vi.spyOn(navigator.clipboard, 'writeText').mockResolvedValue(undefined);
    textareaValue = undefined;
    document.execCommand = vi.fn(() => {
      textareaValue = document.querySelector('textarea')?.value;
      return true;
    });
    renderWithProviders(<ResponseViewer response={response} />);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    Reflect.deleteProperty(document, 'execCommand');
  });

  it.each([false, true])('copies the exact raw body (fallback: %s)', async (useFallback) => {
    if (useFallback) {
      vi.mocked(navigator.clipboard.writeText).mockRejectedValueOnce(new Error('Copy unavailable'));
    }

    await user.click(screen.getByRole('button', { name: 'Raw' }));
    await user.click(screen.getByRole('button', { name: 'Copy' }));

    if (useFallback) {
      expect(document.execCommand).toHaveBeenCalledWith('copy');
      expect(textareaValue).toBe(rawBody);
    } else {
      expect(document.execCommand).not.toHaveBeenCalled();
    }
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith(rawBody);
  });
});
