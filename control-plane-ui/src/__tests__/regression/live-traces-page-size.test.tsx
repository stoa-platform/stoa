// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { LiveTraces, type TraceEntry } from '../../pages/CallFlow/components/LiveTraces';
import { renderWithProviders } from '../../test/helpers';

describe('regression/live-traces-page-size', () => {
  const traces: TraceEntry[] = Array.from({ length: 11 }, (_, i) => ({
    id: String(i + 1),
    route: `/api/${i + 1}`,
    method: 'GET',
    mode: 'edge-mcp',
    statusCode: 200,
    durationMs: 45,
    timestamp: '2026-03-17T12:00:00Z',
    spans: [],
  }));

  it.each([0, -1, NaN, 1.5, Infinity])(
    'uses 10 traces per page for pageSize %s',
    async (pageSize) => {
      const user = userEvent.setup();
      renderWithProviders(<LiveTraces traces={traces} pageSize={pageSize} />);

      expect(screen.getAllByText(/^GET \/api\//)).toHaveLength(10);
      expect(screen.queryByText('GET /api/11')).not.toBeInTheDocument();

      await user.click(screen.getByRole('button', { name: 'Next page' }));
      expect(screen.getByText('GET /api/11')).toBeVisible();
      expect(screen.getByRole('button', { name: 'Next page' })).toBeDisabled();
    }
  );
});
