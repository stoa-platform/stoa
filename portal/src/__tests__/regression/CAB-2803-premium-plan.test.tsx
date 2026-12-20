import { screen, within } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { SubscribeModal } from '../../components/subscriptions/SubscribeModal';
import { mockAPI, renderWithProviders } from '../../test/helpers';

vi.mock('../../hooks/useApplications', () => ({
  useApplications: () => ({ isLoading: false }),
  useCreateApplication: () => ({ isPending: false }),
}));

describe('regression/CAB-2803', () => {
  it('shows the built-in Premium allowance and support without an availability percentage', () => {
    renderWithProviders(
      <SubscribeModal isOpen onClose={vi.fn()} onSubmit={vi.fn()} api={mockAPI()} />
    );

    const premium = within(screen.getByRole('button', { name: /^Premium\b/ }));
    expect(premium.getByText('100,000 requests/day')).toBeInTheDocument();
    expect(premium.getByText('Priority support')).toBeInTheDocument();
    expect(premium.queryByText(/\d\s*%/)).not.toBeInTheDocument();
  });
});
