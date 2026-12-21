import { describe, it, expect } from 'vitest';
import { formatNumber } from '../format';

describe('regression/CAB-3251', () => {
  it('promotes 999999 to 1.0M instead of 1000.0k', () => {
    expect(formatNumber(999999)).toBe('1.0M');
  });

  it('promotes 999950 to 1.0M instead of 1000.0k', () => {
    expect(formatNumber(999950)).toBe('1.0M');
  });

  it('keeps 999949 formatted as 999.9k', () => {
    expect(formatNumber(999949)).toBe('999.9k');
  });

  it('formats 1000000 as 1.0M', () => {
    expect(formatNumber(1000000)).toBe('1.0M');
  });

  it('formats 1500 as 1.5k', () => {
    expect(formatNumber(1500)).toBe('1.5k');
  });

  it('formats 999 as 999', () => {
    expect(formatNumber(999)).toBe('999');
  });
});
