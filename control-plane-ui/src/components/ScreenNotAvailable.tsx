import { useTranslation } from 'react-i18next';
import { Link, Outlet } from 'react-router-dom';
import { config } from '../config';

/** Page shown for a screen that this deployment does not offer. */
export function ScreenNotAvailable() {
  const { t } = useTranslation();
  return (
    <div className="py-24 text-center" data-testid="screen-not-available">
      <h1 className="text-2xl font-bold text-neutral-900 dark:text-white">
        {t('screenNotAvailable.title')}
      </h1>
      <p className="mt-2 text-neutral-600 dark:text-neutral-400">
        {t('screenNotAvailable.description')}
      </p>
      <Link
        to="/"
        className="mt-6 inline-block text-primary-700 dark:text-primary-400 hover:underline"
      >
        {t('screenNotAvailable.backToDashboard')}
      </Link>
    </div>
  );
}

/** Layout route: renders its child routes only when advanced screens are enabled. */
export function AdvancedScreensGuard() {
  return config.features.enableAdvancedScreens ? <Outlet /> : <ScreenNotAvailable />;
}
