import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../test/helpers';
import { QuotaBar } from './QuotaBar';

describe('QuotaBar', () => {
  it('renders the percentage and quota usage', () => {
    renderWithProviders(<QuotaBar used={25} limit={50} />);

    expect(screen.getByText('50% — 25 / 50')).toBeInTheDocument();
  });

  it('hides the percentage when showPercent is false', () => {
    renderWithProviders(<QuotaBar used={25} limit={50} showPercent={false} />);

    expect(screen.getByText('25 / 50')).toBeInTheDocument();
    expect(screen.queryByText(/50%/)).not.toBeInTheDocument();
  });

  it('renders a label only when provided', () => {
    const { rerender } = renderWithProviders(<QuotaBar used={25} limit={50} label="Daily quota" />);

    expect(screen.getByText('Daily quota')).toBeInTheDocument();

    rerender(<QuotaBar used={25} limit={50} />);

    expect(screen.queryByText('Daily quota')).not.toBeInTheDocument();
  });

  it.each([
    [59, 'bg-emerald-500'],
    [60, 'bg-amber-500'],
    [80, 'bg-red-500'],
  ])('uses the expected bar color at %i%%', (used, barColor) => {
    const { container } = renderWithProviders(<QuotaBar used={used} limit={100} />);

    expect(container.querySelector('[style*="width"]')).toHaveClass(barColor);
  });

  it('caps the percentage and bar width at 100% when usage exceeds the limit', () => {
    const { container } = renderWithProviders(<QuotaBar used={125} limit={100} />);

    expect(screen.getByText('100% — 125 / 100')).toBeInTheDocument();
    expect(container.querySelector('[style*="width"]')).toHaveStyle({ width: '100%' });
  });

  it('renders 0% when the limit is zero', () => {
    renderWithProviders(<QuotaBar used={5} limit={0} />);

    expect(screen.getByText('0% — 5 / 0')).toBeInTheDocument();
  });
});
