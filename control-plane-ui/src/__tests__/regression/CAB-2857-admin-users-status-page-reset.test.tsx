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

  it('resets to page one when the status changes from All statuses to Suspended', () => {
    renderWithProviders(<AdminUsers />);

    const pagination = screen.getByText('Page 1 of 2').parentElement!;
    const [nextPage] = within(pagination)
      .getAllByRole('button')
      .filter((button) => !button.hasAttribute('disabled'));
    fireEvent.click(nextPage);
    expect(screen.getByText('Page 2 of 2')).toBeInTheDocument();
    expect(mockUseAdminUsers.mock.lastCall?.[0]).toMatchObject({ status: undefined, page: 2 });

    fireEvent.change(screen.getByRole('combobox', { name: 'Status' }), {
      target: { value: 'suspended' },
    });
    expect(mockUseAdminUsers.mock.lastCall?.[0]).toMatchObject({ status: 'suspended', page: 1 });
  });
});
