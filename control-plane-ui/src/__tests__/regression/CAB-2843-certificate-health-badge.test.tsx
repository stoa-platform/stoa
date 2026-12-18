import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import { CertificateHealthBadge } from '../../components/CertificateHealthBadge';

const now = new Date('2026-01-15T12:00:00Z');
const millisecondsPerDay = 24 * 60 * 60 * 1000;

describe('regression/CAB-2843: certificate health badge thresholds', () => {
  beforeEach(() => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(now);
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it.each([
    { days: 0, label: 'Expired' },
    { days: 1, label: 'Critical' },
    { days: 7, label: 'Critical' },
    { days: 8, label: 'Expiring' },
    { days: 30, label: 'Expiring' },
    { days: 31, label: 'Expiring Soon' },
    { days: 90, label: 'Expiring Soon' },
    { days: 91, label: 'Valid' },
  ])('shows "$label" with $days days remaining', ({ days, label }) => {
    const notAfter = new Date(now.getTime() + days * millisecondsPerDay).toISOString();

    render(<CertificateHealthBadge status="active" notAfter={notAfter} />);

    expect(screen.getByText(label)).toBeInTheDocument();
  });

  describe('regression/certificate-subday-expiry', () => {
    it.each([1000, millisecondsPerDay / 2])('shows Critical with %i ms remaining', (ms) => {
      const notAfter = new Date(now.getTime() + ms).toISOString();
      render(<CertificateHealthBadge status="active" notAfter={notAfter} />);

      expect(screen.getByText('Critical')).toHaveAttribute(
        'title',
        expect.stringMatching(/^Expires in 1 day /)
      );
    });

    it.each([0, -1000])('shows Expired with %i ms remaining', (ms) => {
      const notAfter = new Date(now.getTime() + ms).toISOString();
      render(<CertificateHealthBadge status="active" notAfter={notAfter} />);

      expect(screen.getByText('Expired')).toBeInTheDocument();
    });
  });
});
