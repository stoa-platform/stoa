import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Route, Routes } from 'react-router-dom';
import { expect, it, vi } from 'vitest';
import { BackendApiDetail } from '../../pages/BackendApis/BackendApiDetail';
import { createAuthMock, mockBackendApi, renderWithProviders } from '../../test/helpers';

const { getBackendApi, updateBackendApi, toast } = vi.hoisted(() => ({
  getBackendApi: vi.fn(),
  updateBackendApi: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}));

const auth = createAuthMock('tenant-admin');

vi.mock('../../contexts/AuthContext', () => ({ useAuth: () => auth }));
vi.mock('../../services/backendApisApi', () => ({
  backendApisService: { getBackendApi, updateBackendApi },
}));
vi.mock('@stoa/shared/components/Toast', () => ({ useToastActions: () => toast }));
vi.mock('@stoa/shared/components/ConfirmDialog', () => ({
  useConfirm: () => [vi.fn(), null],
}));

it('retains the display name after a failed save and exits edit mode on retry', async () => {
  const user = userEvent.setup();
  const displayName = 'Updated API';
  const requestError = new Error('Backend is temporarily unavailable');
  const savedApi = mockBackendApi({ display_name: displayName });
  getBackendApi.mockResolvedValueOnce(mockBackendApi()).mockResolvedValue(savedApi);
  updateBackendApi.mockRejectedValueOnce(requestError).mockResolvedValueOnce(savedApi);

  renderWithProviders(
    <Routes>
      <Route path="/backend-apis/:id" element={<BackendApiDetail />} />
    </Routes>,
    { route: '/backend-apis/bapi-1' }
  );

  await user.click(await screen.findByRole('button', { name: 'Edit' }));
  const nameInput = screen.getByRole('textbox', { name: 'Display Name' });
  await user.clear(nameInput);
  await user.type(nameInput, displayName);
  await user.click(screen.getByRole('button', { name: 'Save Changes' }));

  await waitFor(() => {
    expect(toast.error).toHaveBeenCalledWith('Update failed', requestError.message);
  });
  expect(screen.getByRole('textbox', { name: 'Display Name' })).toHaveValue(displayName);
  const retryButton = screen.getByRole('button', { name: 'Save Changes' });
  expect(retryButton).toBeEnabled();

  await user.click(retryButton);

  expect(updateBackendApi).toHaveBeenCalledTimes(2);
  expect(updateBackendApi).toHaveBeenNthCalledWith(
    2,
    auth.user.tenant_id,
    'bapi-1',
    expect.objectContaining({ display_name: displayName })
  );
  expect(await screen.findByRole('heading', { name: displayName })).toBeVisible();
  expect(screen.getByRole('button', { name: 'Edit' })).toBeVisible();
  expect(screen.queryByRole('heading', { name: 'Edit Configuration' })).not.toBeInTheDocument();
});
