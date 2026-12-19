// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { OpenAPISummary } from '../../components/apis/OpenAPISummary';
import { renderWithProviders } from '../../test/helpers';

it('serializes string examples for application/JSON', () => {
  const requestBody = { content: { 'application/JSON': { example: 'hello' } } };
  const spec = { paths: { '/messages': { post: { requestBody } } } };

  renderWithProviders(<OpenAPISummary spec={spec} />);

  expect(screen.getByRole('listitem')).toHaveTextContent('Content-Type: application/JSON "hello"');
});
