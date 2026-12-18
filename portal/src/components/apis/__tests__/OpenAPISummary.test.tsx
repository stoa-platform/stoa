// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { renderWithProviders } from '../../../test/helpers';
import { OpenAPISummary } from '../OpenAPISummary';

describe('OpenAPISummary', () => {
  it('shows API metadata and one row per operation, preferring summaries to IDs', () => {
    const spec = {
      openapi: '3.0.3',
      info: { title: 'Books API', version: '2.1.0', description: 'Browse the library.' },
      paths: {
        '/books': {
          get: { summary: 'List books', operationId: 'listBooks' },
          post: { operationId: 'addBook' },
          parameters: [],
          'x-display': { summary: 'Not an operation' },
        },
        '/books/{id}': { delete: { summary: 'Remove a book' } },
      },
    };
    renderWithProviders(<OpenAPISummary spec={spec} />);

    expect(screen.getByRole('heading', { name: 'Books API' })).toBeInTheDocument();
    expect(screen.getByText('2.1.0')).toBeInTheDocument();
    expect(screen.getByText('Browse the library.')).toBeInTheDocument();
    expect(screen.queryByText('listBooks')).not.toBeInTheDocument();
    const rows = screen.getAllByRole('listitem');
    expect(rows).toHaveLength(3);
    for (const [method, path, label] of [
      ['GET', '/books', 'List books'],
      ['POST', '/books', 'addBook'],
      ['DELETE', '/books/{id}', 'Remove a book'],
    ]) {
      const row = rows.find((item) => within(item).queryByText(method));
      expect(row).toHaveTextContent(path);
      expect(row).toHaveTextContent(label);
    }
  });

  it.each([undefined, null, {}, [], 'invalid', 42])(
    'keeps metadata visible when paths is %j',
    (paths) => {
      renderWithProviders(<OpenAPISummary spec={{ info: { title: 'Books API' }, paths }} />);
      expect(screen.getByText('Books API')).toBeInTheDocument();
      expect(screen.getByText('No operations found')).toBeInTheDocument();
      expect(screen.queryByRole('list')).not.toBeInTheDocument();
    }
  );

  it('handles an empty specification', () => {
    renderWithProviders(<OpenAPISummary spec={{}} />);
    expect(screen.getByText('No operations found')).toBeInTheDocument();
  });

  it('shows operations without info or a label', () => {
    renderWithProviders(<OpenAPISummary spec={{ paths: { '/status': { head: {} } } }} />);
    expect(screen.getByRole('listitem')).toHaveTextContent('HEAD');
    expect(screen.getByText('/status')).toBeInTheDocument();
  });

  it('skips malformed entries and falls back to a valid operation ID', () => {
    const spec = {
      info: { title: {}, version: [], description: false },
      paths: {
        'x-options': { get: {} },
        '/invalid': null,
        '/books': {
          get: null,
          post: [],
          put: 'invalid',
          patch: { summary: {}, operationId: 'updateBook' },
        },
      },
    };
    renderWithProviders(<OpenAPISummary spec={spec} />);
    const row = screen.getByRole('listitem');
    expect(row).toHaveTextContent('PATCH');
    expect(row).toHaveTextContent('updateBook');
  });
});
