import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';

const { mockConfig, mockT } = vi.hoisted(() => ({
  mockConfig: { features: { enableI18n: false } },
  mockT: vi.fn(),
}));

vi.mock('../../config', () => ({
  config: mockConfig,
}));

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: mockT }),
}));

// Avoid initializing the real i18next instance in tests.
vi.mock('../../i18n', () => ({}));

import { SkipLink } from './SkipLink';

describe('SkipLink', () => {
  beforeEach(() => {
    mockT.mockReset();
    mockConfig.features.enableI18n = false;
  });

  it('links to #main-content', () => {
    render(<SkipLink />);

    expect(screen.getByRole('link')).toHaveAttribute('href', '#main-content');
  });

  it('uses the default English label when i18n is disabled', () => {
    render(<SkipLink />);

    expect(screen.getByRole('link', { name: 'Skip to main content' })).toBeInTheDocument();
    expect(mockT).not.toHaveBeenCalled();
  });

  it('uses the translated label when i18n is enabled', () => {
    mockConfig.features.enableI18n = true;
    mockT.mockReturnValue('Aller au contenu principal');

    render(<SkipLink />);

    expect(mockT).toHaveBeenCalledWith('a11y.skipToMain', {
      defaultValue: 'Skip to main content',
    });
    const link = screen.getByRole('link', { name: 'Aller au contenu principal' });
    expect(link).toHaveAttribute('href', '#main-content');
  });
});
