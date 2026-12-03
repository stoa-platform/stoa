import { afterEach, beforeEach, describe, it, expect, vi } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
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

  it('calls changeLanguage on click', () => {
    render(<LanguageToggle />);
    fireEvent.click(screen.getByRole('button'));
    expect(mockChangeLanguage).toHaveBeenCalledWith('fr');
  });

  it.each([
    ['en', 'fr'],
    ['fr', 'en'],
  ])('loads the common namespace when switching from %s to %s', (current, next) => {
    mockLanguage = current;
    render(<LanguageToggle />);

    fireEvent.click(screen.getByRole('button'));

    expect(loadNamespace).toHaveBeenCalledExactlyOnceWith(next, 'common');
  });
});
