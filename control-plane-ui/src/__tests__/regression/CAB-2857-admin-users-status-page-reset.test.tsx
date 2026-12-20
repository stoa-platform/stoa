import { fireEvent, screen, within } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useAuth } from '@/contexts/AuthContext';
import { useAdminUsers } from '@/hooks/useAdminUsers';
import { AdminUsers } from '@/pages/AdminUsers';
import { createAuthMock, renderWithProviders } from '@/test/helpers';

vi.mock('@/contexts/AuthContext', () => ({ useAuth: vi.fn() }));
vi.mock('@/hooks/useAdminUsers', () => ({ useAdminUsers: vi.fn() }));

const mockUseAdminUsers = vi.mocked(useAdminUsers, { partial: true });

describe('regression/CAB-2857', () => {
  beforeEach(() => {
    vi.mocked(useAuth).mockReset().mockReturnValue(createAuthMock('cpi-admin'));
    mockUseAdminUsers.mockReset().mockImplementation(({ page = 1 }) => ({
      data: {
        data: [
          {
            id: 'user-1',
            email: 'user@example.test',
            name: 'Example User',
            roles: ['viewer'],
            tenant_id: null,
            tenant_name: null,
            status: 'suspended',
            last_login_at: null,
            created_at: '2024-01-01T00:00:00Z',
          },
        ],
        total: 26,
        page,
        limit: 25,
      },
      isLoading: false,
      error: null,
    }));
  });

  function renderPageTwo() {
    const view = renderWithProviders(<AdminUsers />);

    const pagination = screen.getByText('Page 1 of 2').parentElement!;
    const [nextPage] = within(pagination)
      .getAllByRole('button')
      .filter((button) => !button.hasAttribute('disabled'));
    fireEvent.click(nextPage);
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(mockUseAdminUsers.mock.lastCall?.[0]).toMatchObject({ status: undefined, page: 2 });
    return view;
  }

  it('resets to page one when the status changes from All statuses to Suspended', () => {
    renderPageTwo();

    fireEvent.change(screen.getByRole('combobox', { name: 'Status' }), {
      target: { value: 'suspended' },
    });
    expect(mockUseAdminUsers.mock.lastCall?.[0]).toMatchObject({ status: 'suspended', page: 1 });
  });

  describe('regression/admin-users-page-clamp', () => {
    it('returns to page one when the total drops from 26 to 25', () => {
      const { rerender } = renderPageTwo();
      mockUseAdminUsers.mockImplementation(({ page = 1 }) => ({
        data: { data: [], total: 25, page, limit: 25 },
        isLoading: false,
      }));
      rerender(<AdminUsers />);
      expect(mockUseAdminUsers.mock.lastCall?.[0].page).toBe(1);
    });

    it('stays on page one when the total is zero', () => {
      mockUseAdminUsers.mockReturnValue({
        data: { data: [], total: 0, page: 1, limit: 25 },
        isLoading: false,
      });
      renderWithProviders(<AdminUsers />);
      expect(mockUseAdminUsers.mock.lastCall?.[0].page).toBe(1);
      expect(screen.getByText('No users found')).toBeInTheDocument();
    });

    it('keeps page two while loading and when the total is unchanged', () => {
      const { rerender } = renderPageTwo();
      mockUseAdminUsers.mockReturnValueOnce({ isLoading: true });
      rerender(<AdminUsers />);
      expect(mockUseAdminUsers.mock.lastCall?.[0].page).toBe(2);
      rerender(<AdminUsers />);
      expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    });
  });
});
