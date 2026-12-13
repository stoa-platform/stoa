// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { APIFilters } from '../../components/apis/APIFilters';
import { renderWithProviders } from '../../test/helpers';

describe('regression/CAB-2887', () => {
  it.each(['search', 'universe', 'audience', 'category'] as const)(
    'clears only the %s filter with Enter',
    async (filter) => {
      const user = userEvent.setup();
      const changes = {
        search: vi.fn(),
        universe: vi.fn(),
        audience: vi.fn(),
        category: vi.fn(),
      };
      renderWithProviders(
        <APIFilters
          search="payments"
          onSearchChange={changes.search}
          universe="prod"
          universes={[{ id: 'prod', label: 'Production' }]}
          onUniverseChange={changes.universe}
          audience="public"
          audienceOptions={[
            { id: 'public', label: 'Public' },
            { id: 'internal', label: 'Internal' },
          ]}
          onAudienceChange={changes.audience}
          category="Finance"
          categories={['Finance']}
          onCategoryChange={changes.category}
        />
      );

      const button = screen.getByRole('button', { name: `Clear ${filter} filter` });
      button.focus();
      await user.keyboard('{Enter}');

      expect(changes[filter]).toHaveBeenCalledExactlyOnceWith('');
      for (const [name, callback] of Object.entries(changes)) {
        if (name !== filter) expect(callback).not.toHaveBeenCalled();
      }
      expect(button).toHaveAttribute('type', 'button');
      expect(button.querySelector('svg')).toHaveAttribute('aria-hidden', 'true');
    }
  );
});
