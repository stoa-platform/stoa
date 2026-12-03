import { describe, it, expect } from 'vitest';
import { routeTitleText, type LocalizedTitle } from './routeTitles';

const title: LocalizedTitle = { en: 'Dashboard', fr: 'Tableau de bord' };

describe('routeTitleText', () => {
  it('returns "Page" when the title is missing', () => {
    expect(routeTitleText(undefined, 'en', false)).toBe('Page');
  });

  it('returns the English title when i18n is disabled, even for French', () => {
    expect(routeTitleText(title, 'fr', false)).toBe('Dashboard');
  });

  it.each(['fr', 'fr-FR'])(
    'returns the French title when i18n is enabled and language is %s',
    (language) => {
      expect(routeTitleText(title, language, true)).toBe('Tableau de bord');
    }
  );

  it('returns the English title when i18n is enabled and language is "en"', () => {
    expect(routeTitleText(title, 'en', true)).toBe('Dashboard');
  });
});
