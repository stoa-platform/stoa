// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CertificateHealthBadge } from '../../components/CertificateHealthBadge';
import { renderWithProviders } from '../../test/helpers';

describe('regression/certificate-invalid-expiry', () => {
  it.each([
    { status: 'active', label: 'Unknown' },
    { status: 'rotating', label: 'Unknown' },
    { status: 'revoked', label: 'Revoked' },
    { status: 'expired', label: 'Expired' },
  ] as const)(
    'shows $label without expiry details for $status certificates',
    ({ status, label }) => {
      renderWithProviders(<CertificateHealthBadge status={status} notAfter="not-a-date" />);

      const badge = screen.getByText(label);
      expect(badge.textContent).toBe(label);
      expect(badge).not.toHaveAttribute('title');
    }
  );

  it('keeps the existing label when the expiry date is absent', () => {
    renderWithProviders(<CertificateHealthBadge status="active" notAfter={null} />);

    expect(screen.getByText('Valid')).not.toHaveAttribute('title');
  });
});
