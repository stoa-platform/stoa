import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { CertificateHealthBadge } from '../../components/CertificateHealthBadge';

describe('regression/expired-badge-tooltip', () => {
  it('hides the future expiry countdown until the certificate is active', () => {
    const notAfter = new Date(Date.now() + 120 * 24 * 60 * 60 * 1000).toISOString();
    const { rerender } = render(<CertificateHealthBadge status="expired" notAfter={notAfter} />);

    expect(screen.getByText('Expired')).not.toHaveAttribute('title');

    rerender(<CertificateHealthBadge status="active" notAfter={notAfter} />);

    expect(screen.getByText('Valid')).toHaveAttribute(
      'title',
      expect.stringContaining('Expires in')
    );
  });
});
