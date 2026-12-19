// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { expect, it } from 'vitest';
import { groupByLabel } from '../../hooks/usePrometheus';

it('skips partially numeric samples when totaling Prometheus values by label', () => {
  const totals = groupByLabel(
    [
      { metric: { job: 'api' }, value: [0, '10'] },
      { metric: { job: 'api' }, value: [0, '12ms'] },
      { metric: { job: 'api' }, value: [0, '1e'] },
      { metric: { job: 'api' }, value: [0, '5'] },
      { metric: { job: 'worker' }, value: [0, '1e2'] },
    ],
    'job'
  );

  expect(totals).toEqual({ api: 15, worker: 100 });
});
