// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { DeployProgress } from '@/components/DeployProgress';
import { renderWithProviders } from '@/test/helpers';

describe('regression/deploy-progress-failed', () => {
  it.each([null, 'unknown'])('shows only a failure alert for step %s', (currentStep) => {
    renderWithProviders(<DeployProgress status="failed" currentStep={currentStep} />);

    const alert = screen.getByRole('alert');
    expect(alert).toHaveTextContent('Deployment failed');
    expect(alert).toHaveClass('text-red-600');
    expect(screen.queryByText(/Validating|Syncing|Health Check|Complete/)).toBeNull();
  });

  it('marks Syncing as failed when the step is sync', () => {
    renderWithProviders(<DeployProgress status="failed" currentStep="sync" />);

    expect(screen.queryByRole('alert')).toBeNull();
    expect(screen.getByText('Validating')).toHaveClass('text-green-600');
    expect(screen.getByText('Syncing')).toHaveClass('text-red-600');
    expect(screen.getByText('Health Check')).toHaveClass('text-muted');
    expect(screen.getByText('Complete')).toHaveClass('text-muted');
  });
});
