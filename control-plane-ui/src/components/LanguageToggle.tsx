import { useTranslation } from 'react-i18next';
import { Globe } from 'lucide-react';
import { LANGUAGE_KEY, loadNamespace } from '../i18n';

const languages = [
  { code: 'en', label: 'EN' },
  { code: 'fr', label: 'FR' },
  { code: 'zh-CN', label: 'ZH' },
] as const;

export function LanguageToggle() {
  const { i18n } = useTranslation();

  const currentIndex = languages.findIndex(({ code }) => code === i18n.language);
  const currentLabel = languages[currentIndex]?.label ?? 'EN';

  const handleToggle = async () => {
    const next = languages[(currentIndex + 1) % languages.length].code;
    await loadNamespace(next, 'common');
    await i18n.changeLanguage(next);
    localStorage.setItem(LANGUAGE_KEY, next);
  };

  return (
    <button
      onClick={handleToggle}
      className="flex items-center gap-1 px-2 py-2 text-sm text-neutral-500 dark:text-neutral-400 hover:text-neutral-700 dark:hover:text-neutral-200 hover:bg-neutral-100 dark:hover:bg-neutral-800 rounded-md transition-colors"
      aria-label={`Switch language (current: ${currentLabel})`}
    >
      <Globe className="h-4 w-4" aria-hidden="true" />
      <span className="text-xs font-medium">{currentLabel}</span>
    </button>
  );
}
