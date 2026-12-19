// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SparklineChart } from '../../components/charts/SparklineChart';

describe('regression/sparkline-gradient-ids', () => {
  it('links each polygon to its own gradient when sparklines share a color', () => {
    const data = [
      { timestamp: 100, value: 10 },
      { timestamp: 200, value: 20 },
    ];
    const { container } = render(
      <>
        <SparklineChart data={data} color="#10b981" />
        <SparklineChart data={data} color="#10b981" />
      </>
    );

    const gradients = container.querySelectorAll('linearGradient');
    expect(gradients).toHaveLength(2);
    expect(gradients[0].id).not.toBe(gradients[1].id);

    for (const gradient of gradients) {
      expect(gradient.id).toMatch(/^sparkline-.+/);
      const polygon = gradient.ownerSVGElement?.querySelector('polygon');
      expect(polygon).toHaveAttribute('fill', `url(#${gradient.id})`);
    }
  });
});
