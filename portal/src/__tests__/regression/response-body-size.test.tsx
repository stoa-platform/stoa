// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { ResponseViewer } from '../../components/testing/ResponseViewer';
import { renderWithProviders } from '../../test/helpers';

const response = {
  status: 200,
  statusText: 'OK',
  headers: {},
  timing: { total: 25 },
};

describe('regression/response-body-size', () => {
  it('shows the size of the raw JSON while displaying formatted JSON', () => {
    renderWithProviders(
      <ResponseViewer response={{ ...response, body: { a: 1 }, rawBody: '{"a":1}' }} />
    );

    expect(screen.getByText('7 B')).toBeInTheDocument();
  });

  it('shows zero bytes for an empty raw body', () => {
    renderWithProviders(<ResponseViewer response={{ ...response, body: null, rawBody: '' }} />);

    expect(screen.getByText('0 B')).toBeInTheDocument();
  });
});
