import { describe, it, expect } from 'vitest';
import { render, screen } from '@testing-library/react';
import type { DeploymentSyncStatus } from '../types';
import { SyncStatusBadge } from './SyncStatusBadge';

describe('SyncStatusBadge', () => {
  it.each<[DeploymentSyncStatus, string]>([
    ['pending', 'Pending'],
    ['syncing', 'Syncing'],
    ['synced', 'Synced'],
    ['drifted', 'Drifted'],
    ['error', 'Error'],
    ['deleting', 'Deleting'],
  ])('shows %s as "%s"', (status, label) => {
    render(<SyncStatusBadge status={status} />);

    expect(screen.getByText(label)).toBeVisible();
  });

  it('shows the raw status when it is unknown', () => {
    const status = 'awaiting-review' as DeploymentSyncStatus;
    render(<SyncStatusBadge status={status} />);

    expect(screen.getByText('awaiting-review')).toBeVisible();
  });

  it('forwards a caller-provided class name to the badge', () => {
    render(<SyncStatusBadge status="synced" className="deployment-badge" />);

    expect(screen.getByText('Synced')).toHaveClass('deployment-badge');
  });
});
