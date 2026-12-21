// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { TrendIndicator } from '@stoa/shared/components/TrendIndicator';

const rising = [10, 10, 10, 10, 20, 20];
const falling = [20, 20, 10, 10, 10, 10];

describe('TrendIndicator', () => {
  it('renders nothing with fewer than six points', () => {
    const data = [10, 10, 10, 20, 20].map((value) => ({ value }));
    const { container } = render(<TrendIndicator data={data} />);

    expect(container).toBeEmptyDOMElement();
  });

  it('renders nothing when the first third averages zero', () => {
    const data = [-10, 10, 10, 10, 20, 20].map((value) => ({ value }));
    const { container } = render(<TrendIndicator data={data} />);

    expect(container).toBeEmptyDOMElement();
  });

  it.each([
    ['shows a rising trend', rising, undefined, '↑', '100.0%', 'text-green-500'],
    ['shows a falling trend', falling, undefined, '↓', '50.0%', 'text-red-500'],
    ['inverts the rising color', rising, true, '↑', '100.0%', 'text-red-500'],
    ['inverts the falling color', falling, true, '↓', '50.0%', 'text-green-500'],
    [
      'uses two points at each end of a seven-point series',
      [8, 12, 100, 100, 100, 20, 25],
      undefined,
      '↑',
      '125.0%',
      'text-green-500',
    ],
    [
      'shows a neutral arrow for a flat series',
      [10, 10, 10, 10, 10, 10],
      undefined,
      '→',
      '0.0%',
      'text-neutral-500',
    ],
  ] as const)('%s', (_name, values, invertColor, arrow, percentage, color) => {
    const data = values.map((value) => ({ value }));
    render(<TrendIndicator data={data} invertColor={invertColor} />);

    const percentageElement = screen.getByText(percentage);
    expect(percentageElement).toBeVisible();
    const indicator = percentageElement.parentElement;
    expect(indicator).toHaveClass(color);
    const arrowElement = screen.getByText(arrow);
    expect(arrowElement).toBeVisible();
    expect(indicator).toContainElement(arrowElement);
  });
});
