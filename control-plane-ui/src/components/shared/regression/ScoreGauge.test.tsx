// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ScoreGauge } from '@stoa/shared/components/ScoreGauge';

describe('regression/CAB-3226', () => {
  it.each([-10, Number.NaN, Number.POSITIVE_INFINITY, Number.NEGATIVE_INFINITY])(
    'clamps bar width to 0%% for non-finite or negative score %s',
    (score) => {
      const { container } = render(<ScoreGauge title="Score" score={score} max={100} />);

      const bar = container.querySelector('div[style]') as HTMLElement;
      expect(bar.style.width).toBe('0%');
    }
  );
});
