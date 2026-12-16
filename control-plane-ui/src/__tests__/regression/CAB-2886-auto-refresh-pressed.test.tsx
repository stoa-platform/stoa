import { useState } from 'react';
import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { AutoRefreshToggle } from '@/pages/CallFlow/components/AutoRefreshToggle';
import { renderWithProviders } from '@/test/helpers';

function ControlledAutoRefresh() {
  const [seconds, setSeconds] = useState(0);
  return <AutoRefreshToggle value={seconds} onChange={setSeconds} />;
}

describe('regression/CAB-2886', () => {
  it('moves the pressed state to the interval activated with the keyboard', async () => {
    const user = userEvent.setup();
    renderWithProviders(<ControlledAutoRefresh />);

    const group = within(screen.getByRole('group', { name: 'Auto-refresh interval' }));
    expect(group.getByRole('button', { pressed: true })).toHaveAccessibleName('Off');
    expect(group.getAllByRole('button', { pressed: false })).toHaveLength(3);

    await user.tab();
    await user.tab();
    expect(group.getByRole('button', { name: '15s' })).toHaveFocus();
    await user.keyboard('{Enter}');

    expect(group.getByRole('button', { pressed: true })).toHaveAccessibleName('15s');
    expect(group.getAllByRole('button', { pressed: false })).toHaveLength(3);
  });
});
