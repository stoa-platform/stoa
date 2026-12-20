import { afterEach, describe, expect, it, vi } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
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
    ['fr', 'zh-CN'],
    ['zh-CN', 'en'],
  ])('persists the selected language when switching from %s to %s', async (current, next) => {
    await i18n.changeLanguage(current);
    localStorage.setItem(LANGUAGE_KEY, current);
    render(<LanguageToggle />);

    await userEvent.click(screen.getByRole('button'));

    expect(i18n.language).toBe(next);
    expect(localStorage.getItem(LANGUAGE_KEY)).toBe(next);
  });
});
