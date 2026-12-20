import { fireEvent, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
import { SkillFormModal } from '../../pages/Skills/SkillFormModal';
import type { SkillEntry } from '../../services/skillsApi';
import { renderWithProviders } from '../../test/helpers';

const skill: SkillEntry = {
  key: 'demo/search',
  name: 'Search',
  tenant_id: 'demo',
  scope: 'tenant',
  priority: 0,
  enabled: true,
  description: null,
  instructions: null,
  tool_ref: null,
  user_ref: null,
};

describe('regression/skill-priority', () => {
  it.each([
    { title: 'preserves zero priority on create', input: '0', expected: 0 },
    { title: 'defaults empty priority to fifty', input: '', expected: 50 },
    { title: 'preserves maximum priority', input: '100', expected: 100 },
    { title: 'preserves priority in exponent notation', input: '1e2', expected: 100 },
  ])('$title', async ({ input, expected }) => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockResolvedValue(undefined);
    renderWithProviders(<SkillFormModal skill={null} onClose={vi.fn()} onSave={onSave} />);

    await user.type(screen.getByLabelText('Key'), skill.key);
    await user.type(screen.getByLabelText('Name'), skill.name);
    await user.type(screen.getByLabelText('Tenant ID'), skill.tenant_id);
    const priority = screen.getByRole('spinbutton', { name: /priority/i });
    // Keep exponent notation intact before the form parses the value.
    fireEvent.change(priority, { target: { value: input } });
    await user.click(screen.getByRole('button', { name: 'Create' }));

    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ priority: expected }));
  });

  it('preserves existing zero priority on update', async () => {
    const user = userEvent.setup();
    const onSave = vi.fn().mockResolvedValue(undefined);
    renderWithProviders(<SkillFormModal skill={skill} onClose={vi.fn()} onSave={onSave} />);

    expect(screen.getByRole('spinbutton', { name: /priority/i })).toHaveValue(0);
    await user.click(screen.getByRole('button', { name: 'Update' }));

    expect(onSave).toHaveBeenCalledWith(expect.objectContaining({ priority: 0 }));
  });
});
