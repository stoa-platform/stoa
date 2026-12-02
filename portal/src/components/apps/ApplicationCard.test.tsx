// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuth } from '../../contexts/AuthContext';
import {
  createAuthMock,
  createMockUser,
  mockApplication,
  renderWithProviders,
  type PersonaRole,
} from '../../test/helpers';
import type { Application } from '../../types';
import { ApplicationCard } from './ApplicationCard';

vi.mock('../../contexts/AuthContext', () => ({ useAuth: vi.fn() }));

const application: Application = {
  ...mockApplication(),
  name: 'Orders API client',
  display_name: 'Orders integration',
  owner_id: 'user-app-owner',
  created_at: new Date(2026, 0, 5, 12).toISOString(),
};

function renderCard(overrides: Partial<Application> = {}, role: PersonaRole = 'viewer') {
  vi.mocked(useAuth).mockReturnValue({ ...createAuthMock(role), register: vi.fn() });
  renderWithProviders(<ApplicationCard application={{ ...application, ...overrides }} />);
}

describe('ApplicationCard', () => {
  beforeEach(() => {
    vi.mocked(useAuth).mockReset();
  });

  it('renders the application details and links to the application page', () => {
    renderCard();

    expect(screen.getByRole('heading', { name: 'Orders API client' })).toBeInTheDocument();
    expect(screen.getByText('client-abc123')).toBeInTheDocument();
    expect(screen.getByText('Test application')).toBeInTheDocument();
    expect(screen.getByRole('link')).toHaveAttribute('href', '/apps/app-1');
  });

  it('renders the fallback when the description is empty', () => {
    renderCard({ description: '' });

    expect(screen.getByText('No description provided')).toBeInTheDocument();
  });

  it.each([
    ['active', 'Active'],
    ['suspended', 'Suspended'],
    ['deleted', 'Deleted'],
    ['unknown', 'Active'],
  ])('renders the %s status as %s', (status, label) => {
    renderCard({ status });

    expect(screen.getByText(label)).toBeInTheDocument();
  });

  it('renders subscription and callback counts', () => {
    renderCard({
      api_subscriptions: ['sub-1', 'sub-2'],
      redirect_uris: [
        'https://app.example.com/callback',
        'https://app.example.com/silent-renew',
        'https://app.example.com/sign-in',
      ],
    });

    expect(screen.getByText('Subscriptions:').parentElement).toHaveTextContent(
      /^Subscriptions: 2$/
    );
    expect(screen.getByText('Callbacks:').parentElement).toHaveTextContent(/^Callbacks: 3$/);
  });

  it('shows zero subscriptions and hides callbacks when both lists are empty', () => {
    renderCard({ api_subscriptions: [], redirect_uris: [] });

    expect(screen.getByText('Subscriptions:').parentElement).toHaveTextContent(
      /^Subscriptions: 0$/
    );
    expect(screen.queryByText('Callbacks:')).not.toBeInTheDocument();
  });

  it('formats the creation date with an en-US short month', () => {
    renderCard();

    expect(screen.getByText('Created Jan 5, 2026')).toBeInTheDocument();
  });

  it('shows the owner to a platform admin viewing an application owned by someone else', () => {
    renderCard({}, 'cpi-admin');

    expect(screen.getByText('user-app-owner')).toBeInTheDocument();
  });

  it.each<PersonaRole>(['tenant-admin', 'devops', 'viewer'])('hides the owner for %s', (role) => {
    renderCard({}, role);

    expect(screen.queryByText('user-app-owner')).not.toBeInTheDocument();
  });

  it('hides the owner when the platform admin owns the application', () => {
    const { id } = createMockUser('cpi-admin');
    renderCard({ owner_id: id }, 'cpi-admin');

    expect(screen.queryByText(id)).not.toBeInTheDocument();
  });

  it('shows no owner text when the owner ID is missing', () => {
    renderCard({ owner_id: undefined }, 'cpi-admin');

    expect(screen.getByRole('link')).toHaveAccessibleName(
      /^Orders API client client-abc123 Active\b/
    );
  });
});
