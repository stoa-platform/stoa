import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { ToolSchemaViewer } from '../../components/tools/ToolSchemaViewer';

describe('regression/CAB-2845', () => {
  it('hides expanded array items when their enclosing object collapses', async () => {
    const user = userEvent.setup();
    render(
      <ToolSchemaViewer
        schema={{
          type: 'object',
          properties: {
            payload: {
              type: 'object',
              properties: {
                entries: {
                  type: 'array',
                  items: { type: 'object', properties: { identifier: { type: 'string' } } },
                },
              },
            },
          },
        }}
      />
    );

    const payload = screen.getByText('payload');
    expect(screen.queryByText('entries')).not.toBeInTheDocument();

    await user.click(payload);
    expect(screen.queryByText('identifier')).not.toBeInTheDocument();

    await user.click(screen.getByText('entries'));
    expect(screen.getByText('identifier')).toBeVisible();

    await user.click(payload);
    expect(screen.queryByText('entries')).not.toBeInTheDocument();
    expect(screen.queryByText('identifier')).not.toBeInTheDocument();
  });
});
