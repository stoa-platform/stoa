import i18n from 'i18next';
import { initReactI18next } from 'react-i18next';

const LANGUAGE_KEY = 'stoa:language';

export const languages = [
  { code: 'en', label: 'EN' },
  { code: 'fr', label: 'FR' },
  { code: 'zh-CN', label: 'ZH' },
] as const;
export type LanguageCode = (typeof languages)[number]['code'];

const namespaces = ['common', 'onboarding', 'catalog', 'workspace', 'apps', 'usage'];
const storedLanguage = localStorage.getItem(LANGUAGE_KEY);
const savedLanguage = languages.find(({ code }) => code === storedLanguage)?.code ?? 'en';

i18n.use(initReactI18next).init({
  lng: savedLanguage,
  fallbackLng: 'en',
  supportedLngs: languages.map(({ code }) => code),
  ns: namespaces,
  defaultNS: 'common',
  interpolation: {
    escapeValue: false,
  },
  resources: {},
});

async function loadNamespace(lng: string, ns: string): Promise<void> {
  if (i18n.hasResourceBundle(lng, ns)) return;
  try {
    const response = await fetch(`/locales/${lng}/${ns}.json`);
    if (response.ok) {
      const data = await response.json();
      i18n.addResourceBundle(lng, ns, data, true, true);
    }
  } catch {
    // Silently fail — fallback language will be used
  }
}

export async function preloadLanguage(language: string): Promise<void> {
  await Promise.all(namespaces.map((ns) => loadNamespace(language, ns)));
}

const initialLanguages = savedLanguage === 'en' ? ['en'] : [savedLanguage, 'en'];
const ready = Promise.all(initialLanguages.map(preloadLanguage));

export { LANGUAGE_KEY, loadNamespace, ready };
export default i18n;
