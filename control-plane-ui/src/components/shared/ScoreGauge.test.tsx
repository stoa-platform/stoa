// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ScoreGauge, type ScoreThreshold } from '@stoa/shared/components/ScoreGauge';

describe('ScoreGauge', () => {
  it.each([
    [95, '95', 'Excellent'],
    [75, '75', 'Good'],
    [55, '55', 'Fair'],
    [10, '10', 'Poor'],
    [90, '90', 'Excellent'],
    [89.6, '90', 'Good'],
  ])('renders score %s as %s with the %s label', (score, value, label) => {
    render(<ScoreGauge title="Score" score={score} />);

    expect(screen.getByText(value)).toBeInTheDocument();
    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('displays a ratio to two decimal places and scales the bar and threshold', () => {
    const { container } = render(<ScoreGauge title="Score" score={0.94} max={1} />);

    expect(screen.getByText('0.94')).toBeInTheDocument();
    expect(screen.getByText('Excellent')).toBeInTheDocument();
    expect(container.querySelector<HTMLDivElement>('div[style]')?.style.width).toBe('94%');
  });

  it('caps the bar width at 100% when the score exceeds the maximum', () => {
    const { container } = render(<ScoreGauge title="Score" score={120} max={100} />);

    expect(container.querySelector<HTMLDivElement>('div[style]')?.style.width).toBe('100%');
  });

  it('shows a zero-width bar, a decimal value, and the Poor label when the maximum is zero', () => {
    const { container } = render(<ScoreGauge title="Score" score={42} max={0} />);

    expect(screen.getByText('42.00')).toBeInTheDocument();
    expect(screen.getByText('Poor')).toBeInTheDocument();
    expect(container.querySelector<HTMLDivElement>('div[style]')?.style.width).toBe('0%');
  });

  const thresholds: ScoreThreshold[] = [
    { min: 80, label: 'On track', bg: 'bg-green-500', text: 'text-green-700' },
    { min: 60, label: 'Needs attention', bg: 'bg-red-500', text: 'text-red-700' },
  ];

  it('renders the matching custom threshold label', () => {
    render(<ScoreGauge title="Score" score={85} thresholds={thresholds} />);

    expect(screen.getByText('On track')).toBeInTheDocument();
  });

  it('falls back to the last custom threshold when the score is below every minimum', () => {
    render(<ScoreGauge title="Score" score={25} thresholds={thresholds} />);

    expect(screen.getByText('Needs attention')).toBeInTheDocument();
  });

  it('renders target text only when a target is provided', () => {
    const target = 'Target: 90';
    const { rerender } = render(<ScoreGauge title="Score" score={75} />);

    expect(screen.queryByText(/^Target:/)).not.toBeInTheDocument();

    rerender(<ScoreGauge title="Score" score={75} target={target} />);

    expect(screen.getByText(target)).toBeInTheDocument();
  });
});
