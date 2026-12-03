import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import i18n from 'i18next';
import { LanguageToggle } from '../../components/LanguageToggle';
import { LANGUAGE_KEY } from '../../i18n';

vi.mock(import('../../i18n'), async (importOriginal) => ({
  ...(await importOriginal()),
  loadNamespace: vi.fn().mockResolvedValue(undefined),
}));

describe('regression/CAB-2842 LanguageToggle', () => {
  afterEach(() => {
    localStorage.removeItem(LANGUAGE_KEY);
  });

  it.each([
    ['en', 'fr'],
    ['fr', 'en'],
  ])('persists the selected language when switching from %s to %s', async (current, next) => {
    await i18n.changeLanguage(current);
    localStorage.setItem(LANGUAGE_KEY, current);
    render(<LanguageToggle />);

    fireEvent.click(screen.getByRole('button'));

    expect(localStorage.getItem(LANGUAGE_KEY)).toBe(next);
  });
});
