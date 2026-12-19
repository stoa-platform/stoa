import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { ToolSchemaViewer } from '../../components/tools/ToolSchemaViewer';

describe('regression/tool-schema-nested-required', () => {
  const address = {
    type: 'object',
    properties: { city: { type: 'string' }, region: { type: 'string' } },
    required: ['city'],
  };

  it.each([
    ['object', address],
    ['array', { type: 'array', items: address }],
  ] as const)('marks only the required fields in a nested %s', async (_, property) => {
    const user = userEvent.setup();
    render(<ToolSchemaViewer schema={{ type: 'object', properties: { location: property } }} />);

    await user.click(screen.getByText('location'));
    expect(screen.getByText('city').parentElement).toHaveTextContent('required');
    expect(screen.getByText('region').parentElement).not.toHaveTextContent('required');
  });
});
