import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { LANGUAGE_KEY, loadNamespace } from '../i18n';
import { LanguageToggle } from './LanguageToggle';

const mockChangeLanguage = vi.fn();
let mockLanguage: string;

vi.mock('react-i18next', () => ({
  useTranslation: () => ({
    i18n: { language: mockLanguage, changeLanguage: mockChangeLanguage },
    t: (key: string) => key,
  }),
}));

vi.mock('../i18n', () => ({
  LANGUAGE_KEY: 'stoa-lang',
  loadNamespace: vi.fn(),
}));

describe('LanguageToggle', () => {
  beforeEach(() => {
    mockLanguage = 'en';
    vi.clearAllMocks();
  });

  afterEach(() => {
    localStorage.removeItem(LANGUAGE_KEY);
  });

  it('renders current language label', () => {
    render(<LanguageToggle />);
    expect(screen.getByText('EN')).toBeInTheDocument();
  });

  it('has accessible label', () => {
    render(<LanguageToggle />);
    expect(screen.getByLabelText('Switch language (current: EN)')).toBeInTheDocument();
  });

  it.each([
    ['en', 'EN', 'fr'],
    ['fr', 'FR', 'zh-CN'],
    ['zh-CN', 'ZH', 'en'],
    ['unknown', 'EN', 'en'],
  ])('loads the common namespace and switches from %s (%s) to %s', async (current, label, next) => {
    mockLanguage = current;
    render(<LanguageToggle />);

    fireEvent.click(screen.getByRole('button', { name: `Switch language (current: ${label})` }));

    expect(loadNamespace).toHaveBeenCalledExactlyOnceWith(next, 'common');
    await waitFor(() => expect(mockChangeLanguage).toHaveBeenCalledExactlyOnceWith(next));
  });
});
