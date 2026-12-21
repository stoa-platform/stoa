// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { UsageStats } from '../../components/tools/UsageStats';

function renderUsageStats(lastCalledAt: string): string {
  return renderToStaticMarkup(
    React.createElement(UsageStats, {
      stats: {
        callsThisMonth: 10,
        callsToday: 2,
        avgLatencyMs: 120,
        successRate: 99.5,
        lastCalledAt,
        errorCount: 0,
      },
    })
  );
}

describe('regression/CAB-3214', () => {
  beforeEach(() => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-01-15T12:00:00Z'));
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it('renders an em dash instead of "Just now" for a future lastCalledAt', () => {
    const html = renderUsageStats('2026-01-17T12:00:00Z');

    expect(html).toContain('—');
    expect(html).not.toContain('Just now');
  });

  it('renders "Just now" for a timestamp 30 seconds ago', () => {
    const html = renderUsageStats('2026-01-15T11:59:30Z');

    expect(html).toContain('Just now');
  });

  it('renders "5m ago" for a timestamp 5 minutes ago', () => {
    const html = renderUsageStats('2026-01-15T11:55:00Z');

    expect(html).toContain('5m ago');
  });
});
