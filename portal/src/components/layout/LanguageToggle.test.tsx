import { readFileSync } from 'node:fs';
import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import i18n, { LANGUAGE_KEY, ready } from '../../i18n';
import { renderWithProviders } from '../../test/helpers';
import { server } from '../../test/mocks/server';
import { LanguageToggle } from './LanguageToggle';

beforeAll(async () => {
  await ready;
  server.listen();
  server.use(
    http.get('*/locales/:language/:file', ({ params }) =>
      HttpResponse.json(
        JSON.parse(readFileSync(`public/locales/${params.language}/${params.file}`, 'utf8'))
      )
    )
  );
});

afterAll(() => {
  server.close();
  localStorage.removeItem(LANGUAGE_KEY);
});

describe('LanguageToggle', () => {
  it('preloads every namespace before switching and persists each language in order', async () => {
    const user = userEvent.setup();
    const namespaces = ['common', 'onboarding', 'catalog', 'workspace', 'apps', 'usage'];
    const missing: string[] = [];
    const checkBundles = (language: string) => {
      for (const ns of namespaces) {
        if (!i18n.hasResourceBundle(language, ns)) missing.push(`${language}/${ns}`);
      }
    };
    i18n.on('languageChanged', checkBundles);
    renderWithProviders(<LanguageToggle />);
    const button = screen.getByRole('button', { name: 'Switch language (current: EN)' });
    expect(button).toHaveTextContent('EN');
    expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');

    for (const [language, label] of [
      ['fr', 'FR'],
      ['zh-CN', 'ZH'],
      ['en', 'EN'],
    ]) {
      await user.click(button);
      await screen.findByRole('button', { name: `Switch language (current: ${label})` });
      expect(button).toHaveTextContent(label);
      expect(i18n.resolvedLanguage).toBe(language);
      expect(localStorage.getItem(LANGUAGE_KEY)).toBe(language);
      expect(missing).toEqual([]);
    }
    i18n.off('languageChanged', checkBundles);
  });
});
