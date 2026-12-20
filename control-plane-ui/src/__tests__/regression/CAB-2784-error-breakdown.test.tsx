import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ErrorBreakdown } from '../../pages/CallFlow/components/ErrorBreakdown';
import { renderWithProviders } from '../../test/helpers';

describe('regression/CAB-2784', () => {
  it('shows the empty state when all error counts are non-positive', () => {
    renderWithProviders(
      <ErrorBreakdown
        errors={[
          { code: '404', count: 0 },
          { code: '500', count: -1 },
        ]}
      />
    );

    expect(screen.getByText('No errors in this period')).toBeInTheDocument();
    expect(screen.queryByTestId('status-code-breakdown')).not.toBeInTheDocument();
  });
});
