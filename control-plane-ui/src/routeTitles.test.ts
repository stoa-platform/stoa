import { describe, it, expect } from 'vitest';
import { routeTitleText, type LocalizedTitle } from './routeTitles';

const title: LocalizedTitle = { en: 'Dashboard', fr: 'Tableau de bord', 'zh-CN': '仪表盘' };

describe('routeTitleText', () => {
  it('returns "Page" when the title is missing', () => {
    expect(routeTitleText(undefined, 'en', false)).toBe('Page');
  });

  it.each(['fr', 'zh-CN'])('keeps English for %s when i18n is disabled', (language) => {
    expect(routeTitleText(title, language, false)).toBe('Dashboard');
  });

  it.each(['fr', 'fr-FR'])(
    'returns the French title when i18n is enabled and language is %s',
    (language) => {
      expect(routeTitleText(title, language, true)).toBe('Tableau de bord');
    }
  );

  it.each(['zh', 'zh-CN', 'ZH-cn'])('returns the Chinese title for %s', (language) => {
    expect(routeTitleText(title, language, true)).toBe('仪表盘');
  });

  it.each(['en', 'de'])('uses English for %s', (language) => {
    expect(routeTitleText(title, language, true)).toBe('Dashboard');
  });
});
