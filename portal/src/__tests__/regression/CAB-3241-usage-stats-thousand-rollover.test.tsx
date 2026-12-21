import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import { UsageStats } from '../../components/tools/UsageStats';

describe('regression/CAB-3241', () => {
  it.each([
    [999_949, '999.9K'],
    [999_950, '1.0M'],
    [999_999, '1.0M'],
    [1_000_000, '1.0M'],
  ])('formats %d calls as %s', (callsThisMonth, expected) => {
    render(<UsageStats stats={{ callsThisMonth }} />);
    expect(screen.getByText(expected)).toBeInTheDocument();
  });
});
