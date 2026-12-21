// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { fireEvent, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { config } from '@/config';
import * as auth from '@/contexts/AuthContext';
import { AuditLog } from '@/pages/AuditLog';
import { createAuthMock, renderWithProviders, type PersonaRole } from '@/test/helpers';
import { server } from '@/test/mocks/server';

const audit = `${config.api.baseUrl}/v1/audit`;
const verify = `${audit}/transfers/verify`;
const panel = 'Verify transfer audit chain';
const journal = '{"seq":1,"size_bytes":9007199254740993}\n{"seq":2}\n';

beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
afterEach(() => {
  server.resetHandlers();
  vi.restoreAllMocks();
});
afterAll(() => server.close());

async function renderAudit(role: PersonaRole) {
  vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock(role));
  server.use(http.get(`${audit}/*`, () => HttpResponse.json({ entries: [], total: 0 })));
  renderWithProviders(<AuditLog />);
  await screen.findByText('No audit entries');
}

async function openPanel(role: PersonaRole = 'cpi-admin') {
  await renderAudit(role);
  fireEvent.click(screen.getByText(panel));
  return {
    input: screen.getByRole('textbox', { name: 'Transfer journal (JSONL)' }),
    file: screen.getByLabelText('Upload a .jsonl file'),
    button: screen.getByRole('button', { name: 'Verify chain' }),
  };
}

describe('regression/CAB-3278', () => {
  it.each<PersonaRole>(['devops', 'viewer'])('hides verification for %s', async (role) => {
    await renderAudit(role);
    expect(screen.queryByText(panel)).not.toBeInTheDocument();
  });

  it('posts the events in order and displays the valid chain until edited', async () => {
    const head = 'a'.repeat(64);
    const received = vi.fn();
    server.use(
      http.post(verify, async ({ request }) => {
        received(request.headers.get('content-type'), await request.text());
        return HttpResponse.json({
          valid: true,
          transfer_id: 'transfer-7',
          event_count: 2,
          head_hash: head,
          clock_sources: ['local', 'ntp'],
          error: null,
        });
      })
    );
    const { input, button } = await openPanel('tenant-admin');
    fireEvent.change(input, { target: { value: journal } });
    fireEvent.click(button);
    expect(await screen.findByText('Valid chain')).toBeVisible();
    expect(received).toHaveBeenCalledWith(
      expect.stringContaining('application/json'),
      '{"events":[{"seq":1,"size_bytes":9007199254740993},{"seq":2}]}'
    );
    for (const value of ['transfer-7', '2', head, 'local, ntp']) {
      expect(screen.getByRole('status')).toHaveTextContent(value);
    }
    fireEvent.change(input, { target: { value: '{}' } });
    expect(screen.queryByText('Valid chain')).not.toBeInTheDocument();
  });

  it('shows the tampering error as text for an uploaded journal', async () => {
    const error = 'Hash mismatch at <b>event 2</b>';
    server.use(http.post(verify, () => HttpResponse.json({ valid: false, error })));
    const { file, button } = await openPanel();
    fireEvent.change(file, { target: { files: [new File([journal], 'audit.jsonl')] } });
    await screen.findByDisplayValue(/"seq":2/);
    fireEvent.click(button);
    expect(await screen.findByText('Invalid chain')).toBeVisible();
    expect(screen.getByText(error)).toBeVisible();
  });

  it('disables submission for empty and whitespace-only input', async () => {
    const { input, button } = await openPanel();
    expect(button).toBeDisabled();
    fireEvent.change(input, { target: { value: '  \n\t' } });
    expect(button).toBeDisabled();
  });

  it('rejects files larger than 5 MiB before reading them', async () => {
    const { file, button } = await openPanel();
    const large = new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'large.jsonl');
    const read = vi.spyOn(large, 'text');
    fireEvent.change(file, { target: { files: [large] } });
    expect(screen.getByRole('alert')).toHaveTextContent('5 MiB');
    expect(read).not.toHaveBeenCalled();
    expect(button).toBeDisabled();
  });

  it('allows retry after a network failure', async () => {
    server.use(http.post(verify, () => HttpResponse.error()));
    const { input, button } = await openPanel();
    fireEvent.change(input, { target: { value: journal } });
    fireEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent('connection');
    expect(button).toBeEnabled();
  });

  it('reports the malformed line and distinguishes HTTP errors from invalid chains', async () => {
    server.use(http.post(verify, () => new HttpResponse(null, { status: 413 })));
    const { input, button } = await openPanel();
    fireEvent.change(input, { target: { value: '{}\n{' } });
    fireEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent('line 2');
    fireEvent.change(input, { target: { value: journal } });
    fireEvent.click(button);
    expect(await screen.findByRole('alert')).toHaveTextContent('1 MiB');
    expect(screen.queryByText('Invalid chain')).not.toBeInTheDocument();
  });
});
