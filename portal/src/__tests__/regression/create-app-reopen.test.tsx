import { fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { CreateAppModal } from '../../components/apps/CreateAppModal';
import { renderWithProviders } from '../../test/helpers';

it('keeps inputs on error and resets them when reopened after creation', async () => {
  const user = userEvent.setup();
  const onSubmit = vi.fn().mockResolvedValue(undefined);
  const props = { isOpen: true, onClose: vi.fn(), onSubmit };
  const { rerender } = renderWithProviders(<CreateAppModal {...props} />);
  const change = (label: RegExp, value: string) =>
    fireEvent.change(screen.getByLabelText(label), { target: { value } });

  change(/application name/i, 'Sample app');
  change(/description/i, 'Sample description');
  change(/security profile/i, 'fapi_baseline');
  change(/jwks uri/i, 'https://example.com/keys');
  change(/callback url 1/i, 'https://example.com/callback');
  fireEvent.click(screen.getByText('Add another URL'));

  const submit = screen.getByRole('button', { name: 'Create Application' });
  await user.click(submit);
  rerender(<CreateAppModal {...props} error="Try again" />);
  expect(screen.getByLabelText(/application name/i)).toHaveValue('Sample app');
  await user.click(submit);
  expect(onSubmit).toHaveBeenCalledTimes(2);

  rerender(<CreateAppModal {...props} isOpen={false} />);
  rerender(<CreateAppModal {...props} />);
  expect(screen.getByLabelText(/application name/i)).toHaveValue('');
  expect(screen.getByLabelText(/description/i)).toHaveValue('');
  expect(screen.getByLabelText(/security profile/i)).toHaveValue('oauth2_public');
  expect(screen.getByLabelText(/callback url 1/i)).toHaveValue('');
  expect(screen.queryByLabelText(/callback url 2/i)).toBeNull();
  change(/security profile/i, 'fapi_baseline');
  expect(screen.getByLabelText(/jwks uri/i)).toHaveValue('');
});
