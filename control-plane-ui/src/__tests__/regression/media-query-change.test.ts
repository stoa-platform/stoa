// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { cleanup, renderHook } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { useMediaQuery } from '../../hooks/useMediaQuery';

describe('regression/media-query-change', () => {
  const originalMatchMedia = window.matchMedia;

  afterEach(() => {
    cleanup();
    window.matchMedia = originalMatchMedia;
  });

  it('updates matches when the query changes without a change event', () => {
    const narrow = '(max-width: 767px)';
    const wide = '(min-width: 768px)';
    window.matchMedia = (query) => ({ ...originalMatchMedia(query), matches: query === wide });

    const { result, rerender } = renderHook((query: string) => useMediaQuery(query), {
      initialProps: narrow,
    });
    expect(result.current).toBe(false);

    rerender(wide);
    expect(result.current).toBe(true);

    rerender(narrow);
    expect(result.current).toBe(false);
  });
});
