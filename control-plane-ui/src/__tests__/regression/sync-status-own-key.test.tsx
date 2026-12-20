import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { SyncStatusBadge } from '../../components/SyncStatusBadge';
import type { DeploymentSyncStatus } from '../../types';

describe('SyncStatusBadge', () => {
  it.each(['constructor', 'toString'])('shows the unknown status "%s"', (status) => {
    render(<SyncStatusBadge status={status as DeploymentSyncStatus} />);

    expect(screen.getByText(status)).toBeVisible();
  });
});
