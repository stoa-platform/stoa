// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { QuickStartGuide } from '../../components/tools/QuickStartGuide';
import { renderWithProviders } from '../../test/helpers';
import type { MCPTool } from '../../types';

it('escapes JSON argument quotes in the Python SDK example', () => {
  const tool: MCPTool = {
    name: 'get_weather',
    description: 'Get the weather',
    inputSchema: {
      type: 'object',
      properties: { city: { type: 'string', default: 'Paris' } },
    },
  };
  renderWithProviders(<QuickStartGuide tool={tool} />);
  fireEvent.click(screen.getByRole('button', { name: 'Python SDK' }));

  expect(screen.getByText(/from anthropic import Anthropic/)).toHaveTextContent(
    String.raw`"content": "Use the get_weather tool with: {\"city\":\"Paris\"}"`
  );
});
