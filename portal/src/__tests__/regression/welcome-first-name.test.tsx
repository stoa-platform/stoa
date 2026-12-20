import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { WelcomeHeader } from '../../components/dashboard/WelcomeHeader';
import { config } from '../../config';
import '../../i18n';
import { createMockUser, renderWithProviders } from '../../test/helpers';

it('greets the user by first name despite surrounding spaces and a tab between names', () => {
  const user = { ...createMockUser('viewer'), name: '  Alice\tSmith  ' };
  const originalEnableI18n = config.features.enableI18n;
  try {
    config.features.enableI18n = false;
    renderWithProviders(<WelcomeHeader user={user} />);
    expect(screen.getByRole('heading')).toHaveTextContent(/, Alice!$/);
  } finally {
    config.features.enableI18n = originalEnableI18n;
  }
});
