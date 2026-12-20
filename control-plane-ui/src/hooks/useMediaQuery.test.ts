// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useMediaQuery } from './useMediaQuery';

function createMediaQueryList(query: string, matches = false) {
  const target = new EventTarget();

  return {
    media: query,
    matches,
    onchange: null,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(target.addEventListener.bind(target)),
    removeEventListener: vi.fn(target.removeEventListener.bind(target)),
    dispatchEvent: target.dispatchEvent.bind(target),
  } satisfies MediaQueryList;
}

describe('useMediaQuery', () => {
  const query = '(max-width: 767px)';
  const originalMatchMedia = window.matchMedia;
  const matchMedia = vi.fn<typeof window.matchMedia>();

  beforeEach(() => {
    matchMedia.mockReset();
    window.matchMedia = matchMedia;
  });

  afterEach(() => {
    cleanup();
    window.matchMedia = originalMatchMedia;
  });

  it.each([true, false])(
    'returns %s when the media query has that match state at mount',
    (matches) => {
      matchMedia
        .mockReturnValueOnce(createMediaQueryList(query, matches))
        .mockReturnValue(createMediaQueryList(query, !matches));

      const { result } = renderHook(() => useMediaQuery(query));

      expect(result.current).toBe(matches);
    }
  );

  it('passes the query to matchMedia for initialization and subscription', () => {
    const media = createMediaQueryList(query);
    matchMedia.mockReturnValue(media);

    const { rerender } = renderHook(() => useMediaQuery(query));

    expect(matchMedia).toHaveBeenNthCalledWith(1, query);
    expect(matchMedia).toHaveBeenNthCalledWith(2, query);
    expect(media.addEventListener).toHaveBeenCalledExactlyOnceWith('change', expect.any(Function));

    rerender();

    expect(matchMedia).toHaveBeenCalledTimes(2);
    expect(media.addEventListener).toHaveBeenCalledTimes(1);
  });

  it('reads the current media query match state on change events', () => {
    const media = createMediaQueryList(query);
    matchMedia.mockReturnValue(media);
    const { result } = renderHook(() => useMediaQuery(query));

    expect(result.current).toBe(false);

    act(() => {
      media.matches = true;
      media.dispatchEvent(Object.assign(new Event('change'), { matches: false }));
    });
    expect(result.current).toBe(true);

    act(() => {
      media.matches = false;
      media.dispatchEvent(Object.assign(new Event('change'), { matches: true }));
    });
    expect(result.current).toBe(false);
  });

  it('removes the registered change listener on unmount', () => {
    const media = createMediaQueryList(query);
    matchMedia.mockReturnValue(media);
    const { unmount } = renderHook(() => useMediaQuery(query));
    const listener = media.addEventListener.mock.calls[0][1];

    unmount();

    expect(media.removeEventListener).toHaveBeenCalledExactlyOnceWith('change', listener);
  });

  it('removes the old listener before looking up and subscribing to a new query', () => {
    const nextQuery = '(min-width: 768px)';
    const media = createMediaQueryList(query);
    const nextMedia = createMediaQueryList(nextQuery);
    matchMedia.mockReturnValue(media);
    const { result, rerender } = renderHook(({ query }) => useMediaQuery(query), {
      initialProps: { query },
    });
    const listener = media.addEventListener.mock.calls[0][1];
    matchMedia.mockClear().mockReturnValue(nextMedia);

    rerender({ query: nextQuery });

    expect(media.removeEventListener).toHaveBeenCalledExactlyOnceWith('change', listener);
    expect(media.removeEventListener).toHaveBeenCalledBefore(matchMedia);
    expect(matchMedia).toHaveBeenCalledExactlyOnceWith(nextQuery);
    expect(matchMedia).toHaveBeenCalledBefore(nextMedia.addEventListener);
    expect(nextMedia.addEventListener).toHaveBeenCalledExactlyOnceWith(
      'change',
      expect.any(Function)
    );

    act(() => {
      nextMedia.matches = true;
      nextMedia.dispatchEvent(new Event('change'));
    });
    expect(result.current).toBe(true);

    act(() => {
      media.dispatchEvent(new Event('change'));
    });
    expect(result.current).toBe(true);
  });
});
