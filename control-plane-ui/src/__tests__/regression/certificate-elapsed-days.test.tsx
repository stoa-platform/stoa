// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CertificateHealthBadge } from '../../components/CertificateHealthBadge';
import { renderWithProviders } from '../../test/helpers';

describe('regression/certificate-elapsed-days', () => {
  it('shows one full day after 25 hours have elapsed', () => {
    const notAfter = new Date(Date.now() - 25 * 60 * 60 * 1000).toISOString();
    renderWithProviders(<CertificateHealthBadge status="expired" notAfter={notAfter} />);

    expect(screen.getByText('Expired')).toHaveAttribute('title', 'Expired 1 day ago');
  });
});
