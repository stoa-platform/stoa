// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it } from 'vitest';
import { groupByLabel } from '../../hooks/usePrometheus';

describe('regression/v42-prometheus-labels', () => {
  const sample = (label: string, value: string) => ({
    metric: { label },
    value: [0, value] as [number, string],
  });

  it.each(['NaN', '+Inf', '-Inf', 'Infinity'])('skips %s without losing totals', (value) => {
    const samples = [sample('a', '10'), sample('a', value), sample('a', '5'), sample('b', value)];
    expect(groupByLabel(samples, 'label')).toEqual({ a: 15 });
  });

  it('keeps zero and negative values', () => {
    const samples = [sample('', '0'), sample('a', '-7'), sample('a', '2')];
    expect(groupByLabel(samples, 'label')).toEqual({ '(unlabelled)': 0, a: -5 });
  });
});
