// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useDebounce } from './useDebounce';

function advanceTime(ms: number) {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
}

describe('useDebounce', () => {
  const delay = 300;

  beforeEach(() => {
    vi.useFakeTimers();
  });

  afterEach(() => {
    cleanup();
    vi.useRealTimers();
  });

  it('returns the initial value immediately', () => {
    const { result } = renderHook(() => useDebounce('initial', delay));

    expect(result.current).toBe('initial');
  });

  it('keeps the previous value until the delay elapses after a value change', () => {
    const { result, rerender } = renderHook(({ value }) => useDebounce(value, delay), {
      initialProps: { value: 'initial' },
    });

    rerender({ value: 'updated' });
    expect(result.current).toBe('initial');

    advanceTime(delay - 1);
    expect(result.current).toBe('initial');

    advanceTime(1);
    expect(result.current).toBe('updated');
  });

  it('only emits the last of several rapid value changes', () => {
    const { result, rerender } = renderHook(({ value }) => useDebounce(value, delay), {
      initialProps: { value: 'initial' },
    });

    rerender({ value: 'first' });
    advanceTime(100);
    rerender({ value: 'second' });
    advanceTime(100);
    rerender({ value: 'last' });

    advanceTime(100);
    expect(result.current).toBe('initial');

    advanceTime(100);
    expect(result.current).toBe('initial');

    advanceTime(99);
    expect(result.current).toBe('initial');

    advanceTime(1);
    expect(result.current).toBe('last');
  });

  it('restarts a pending update when only the delay changes', () => {
    const { result, rerender } = renderHook(({ value, wait }) => useDebounce(value, wait), {
      initialProps: { value: 'initial', wait: delay },
    });

    rerender({ value: 'updated', wait: delay });
    advanceTime(100);

    const newDelay = 500;
    rerender({ value: 'updated', wait: newDelay });
    advanceTime(newDelay - 1);
    expect(result.current).toBe('initial');

    advanceTime(1);
    expect(result.current).toBe('updated');
  });

  it('clears the pending update on unmount', () => {
    const { result, rerender, unmount } = renderHook(({ value }) => useDebounce(value, delay), {
      initialProps: { value: 'initial' },
    });

    rerender({ value: 'updated' });
    expect(vi.getTimerCount()).toBe(1);

    unmount();
    expect(vi.getTimerCount()).toBe(0);

    advanceTime(delay);
    expect(result.current).toBe('initial');
  });
});
