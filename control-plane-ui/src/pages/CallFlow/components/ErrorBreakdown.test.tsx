import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../../test/helpers';
import { ErrorBreakdown } from './ErrorBreakdown';

const emptyMessage = 'No errors in this period';
const errors = [{ code: '500', count: 3 }];

describe('ErrorBreakdown', () => {
  it.each([
    { scenario: 'no entries', entries: [] },
    {
      scenario: 'only zero counts',
      entries: [
        { code: '404', count: 0 },
        { code: '500', count: 0 },
      ],
    },
  ])('shows the default empty message with $scenario', ({ entries }) => {
    renderWithProviders(<ErrorBreakdown errors={entries} />);

    expect(screen.getByText(emptyMessage)).toBeInTheDocument();
  });

  it('shows a custom empty message', () => {
    renderWithProviders(<ErrorBreakdown errors={[]} emptyMessage="No server errors" />);

    expect(screen.getByText('No server errors')).toBeInTheDocument();
    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument();
  });

  it('shows the chart with its default test ID when errors are present', () => {
    renderWithProviders(<ErrorBreakdown errors={errors} />);

    expect(screen.getByTestId('status-code-breakdown')).toBeInTheDocument();
    expect(screen.queryByText(emptyMessage)).not.toBeInTheDocument();
  });

  it('uses the supplied chart test ID', () => {
    renderWithProviders(<ErrorBreakdown errors={errors} testId="server-error-breakdown" />);

    expect(screen.getByTestId('server-error-breakdown')).toBeInTheDocument();
    expect(screen.queryByTestId('status-code-breakdown')).not.toBeInTheDocument();
  });
});
