import { screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { PlanSelector } from '../../components/consumers/PlanSelector';
import { renderWithProviders } from '../../test/helpers';
import type { Plan } from '../../types';

it.each<[number, string]>([
  [1_500, '1.5K'],
  [1_500_000, '1.5M'],
  [1_250, '1.25K'],
  [1_000, '1K'],
])('displays a monthly plan limit of %i as %s', (limit, label) => {
  const plan: Plan = {
    id: 'plan-1',
    slug: 'basic',
    name: 'Basic',
    tenant_id: 'tenant-1',
    requires_approval: false,
    status: 'active',
    created_at: '2026-01-01T00:00:00Z',
    updated_at: '2026-01-01T00:00:00Z',
    monthly_request_limit: limit,
  };

  renderWithProviders(<PlanSelector plans={[plan]} selectedPlanId={null} onSelect={vi.fn()} />);
  expect(screen.getByText(`${label} req/month`)).toBeInTheDocument();
});
