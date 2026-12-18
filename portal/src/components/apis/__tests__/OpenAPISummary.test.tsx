// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it, vi } from 'vitest';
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

  it('renders HTTP examples and prepares only the selected operation for testing', async () => {
    const user = userEvent.setup();
    const onTryIt = vi.fn();
    const parameters = [
      { in: 'path', name: 'id', schema: { example: 'A/B' } },
      { in: 'query', name: 'notify', example: true },
    ];
    const patchOperation = {
      parameters: [
        { in: 'query', name: 'notify', example: false },
        { in: 'header', name: 'X-Edition', examples: { first: { value: 0 } } },
      ],
      requestBody: { content: { 'application/json': { example: { title: 'Dune' } } } },
      responses: {
        200: { content: { 'application/json': { examples: { saved: { value: { id: 8 } } } } } },
        404: { description: 'Book not found' },
      },
    };
    const spec = { paths: { '/books/{id}': { parameters, get: {}, patch: patchOperation } } };
    renderWithProviders(<OpenAPISummary spec={spec} onTryIt={onTryIt} />);

    const [get, patch] = screen.getAllByRole('listitem');
    expect(get).toHaveTextContent('GET /books/A%2FB?notify=true HTTP/1.1');
    expect(get).not.toHaveTextContent('Dune');
    expect(patch).toHaveTextContent('PATCH /books/A%2FB?notify=false HTTP/1.1');
    expect(patch).toHaveTextContent('X-Edition: 0');
    expect(patch).toHaveTextContent('"title": "Dune"');
    expect(patch).toHaveTextContent('200 { "id": 8 }');
    expect(patch).toHaveTextContent('404 Book not found');
    expect(onTryIt).not.toHaveBeenCalled();
    await user.click(within(patch).getByRole('button', { name: /Try It/ }));
    expect(onTryIt.mock.calls[0][0]).toMatchObject({ method: 'PATCH', path: '/books/A%2FB' });
  });

  it('skips invalid examples and preserves path placeholders and schema examples', () => {
    const post = {
      parameters: [null, {}, { name: 'id', in: 'path' }],
      requestBody: { content: { 'application/json': { schema: { example: [1, 2] } } } },
      responses: { 200: null, 201: { content: { 'text/plain': { example: 'Created' } } } },
    };
    renderWithProviders(<OpenAPISummary spec={{ paths: { '/books/{id}': { post } } }} />);
    const row = screen.getByRole('listitem');
    expect(row).toHaveTextContent('POST /books/{id} HTTP/1.1');
    expect(row).toHaveTextContent('[ 1, 2 ]');
    expect(row).toHaveTextContent('Created');
    expect(screen.queryByRole('button', { name: /Try It/ })).not.toBeInTheDocument();
  });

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
