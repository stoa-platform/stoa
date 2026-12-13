// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AutoRefreshToggle } from '@/pages/CallFlow/components/AutoRefreshToggle';
import { renderWithProviders } from '@/test/helpers';

function ControlledToggle() {
  const [value, setValue] = useState(15);
  return <AutoRefreshToggle value={value} onChange={setValue} />;
}

describe('regression/CAB-2886', () => {
  it('moves the pressed state to the interval selected with the keyboard', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ControlledToggle />);

    const group = within(screen.getByRole('group', { name: 'Auto-refresh interval' }));
    expect(group.getByRole('button', { pressed: true })).toHaveAccessibleName('15s');
    expect(group.getAllByRole('button', { pressed: false })).toHaveLength(3);

    await user.tab();
    expect(group.getByRole('button', { name: 'Off' })).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(group.getByRole('button', { pressed: true })).toHaveAccessibleName('Off');
    expect(group.getAllByRole('button', { pressed: false })).toHaveLength(3);
  });
});
