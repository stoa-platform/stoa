import { afterEach, describe, it, expect } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { TrendIndicator } from '../TrendIndicator';

describe('regression/CAB-3243', () => {
  afterEach(() => {
    cleanup();
  });

  const flatData: { value: number }[] = Array(6).fill({ value: 5 });

  it('should render neutral arrow without red or green color for flat data', () => {
    const { container } = render(<TrendIndicator data={flatData} />);

    expect(screen.getByText('\u2192')).toBeTruthy();
    expect(screen.queryByText('\u2193')).toBeNull();
    expect(screen.getByText('0.0%')).toBeTruthy();
    expect(container.firstElementChild?.className).toContain('text-neutral-500');
    expect(container.innerHTML).not.toContain('text-red-500');
    expect(container.innerHTML).not.toContain('text-green-500');
  });

  it('should render neutral arrow without red or green color for flat data with invertColor', () => {
    const { container } = render(<TrendIndicator data={flatData} invertColor={true} />);

    expect(screen.getByText('\u2192')).toBeTruthy();
    expect(screen.queryByText('\u2193')).toBeNull();
    expect(screen.getByText('0.0%')).toBeTruthy();
    expect(container.firstElementChild?.className).toContain('text-neutral-500');
    expect(container.innerHTML).not.toContain('text-red-500');
    expect(container.innerHTML).not.toContain('text-green-500');
  });

  it('should render up arrow for a rising series', () => {
    const risingData = [10, 10, 10, 10, 20, 20].map((value) => ({ value }));
    const { container } = render(<TrendIndicator data={risingData} />);

    expect(screen.getByText('\u2191')).toBeTruthy();
    expect(screen.queryByText('\u2192')).toBeNull();
    expect(screen.queryByText('\u2193')).toBeNull();
    expect(container.firstElementChild?.className).toContain('text-green-500');
  });

  it('should render down arrow for a falling series', () => {
    const fallingData = [20, 20, 10, 10, 10, 10].map((value) => ({ value }));
    const { container } = render(<TrendIndicator data={fallingData} />);

    expect(screen.getByText('\u2193')).toBeTruthy();
    expect(screen.queryByText('\u2192')).toBeNull();
    expect(screen.queryByText('\u2191')).toBeNull();
    expect(container.firstElementChild?.className).toContain('text-red-500');
  });
});
