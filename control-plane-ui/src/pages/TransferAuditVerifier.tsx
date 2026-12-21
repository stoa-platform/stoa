// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { useState, type ChangeEvent } from 'react';
import { apiService, type TransferChainVerifyResponse } from '../services/api';

const MAX_FILE_BYTES = 5 * 1024 * 1024;

function verificationError(err: unknown) {
  if (err instanceof SyntaxError) return err.message;
  const status = (err as { response?: { status?: number } } | null)?.response?.status;
  if (status === 413) return 'The verification request exceeds the 1 MiB API limit.';
  if (status === 422) return 'Check the event format and the 1,000-event limit.';
  if (status === 403) return 'You do not have permission to verify transfer journals.';
  return status
    ? `Verification failed (HTTP ${status}). Please try again.`
    : 'Could not reach the verification service. Check your connection and try again.';
}

export function TransferAuditVerifier() {
  const [jsonl, setJsonl] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<TransferChainVerifyResponse | null>(null);
  const [error, setError] = useState('');

  function updateJournal(value: string) {
    setJsonl(value);
    setResult(null);
    setError('');
  }

  async function loadFile({ currentTarget }: ChangeEvent<HTMLInputElement>) {
    const file = currentTarget.files?.[0];
    if (!file) return;
    currentTarget.value = '';
    updateJournal('');
    if (!file.name.toLowerCase().endsWith('.jsonl')) return setError('Choose a .jsonl file.');
    if (file.size > MAX_FILE_BYTES) return setError('The selected file exceeds the 5 MiB limit.');

    setBusy(true);
    try {
      setJsonl(await file.text());
    } catch {
      setError('Could not read the file. Try pasting the journal instead.');
    } finally {
      setBusy(false);
    }
  }

  async function verify() {
    setBusy(true);
    setResult(null);
    setError('');
    try {
      setResult(await apiService.verifyTransferAuditChain(jsonl));
    } catch (err) {
      setError(verificationError(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <details
      data-testid="audit-transfer-verifier"
      className="rounded-lg bg-white p-4 text-sm text-neutral-800 shadow dark:bg-neutral-800 dark:text-neutral-100"
    >
      <summary className="cursor-pointer font-medium">Verify transfer audit chain</summary>
      <fieldset disabled={busy} className="mt-4 space-y-3">
        <p>
          Paste one JSON object per line or choose a .jsonl file up to 5 MiB. The API accepts up to
          1,000 events and 1 MiB per request.
        </p>
        <input
          type="file"
          accept=".jsonl"
          aria-label="Upload a .jsonl file"
          onChange={loadFile}
          className="max-w-full"
        />
        <label className="block">
          Transfer journal (JSONL)
          <textarea
            rows={5}
            spellCheck={false}
            value={jsonl}
            onChange={(e) => updateJournal(e.target.value)}
            className="mt-1 block w-full rounded-lg border border-neutral-300 p-2 font-mono dark:border-neutral-600 dark:bg-neutral-900"
          />
        </label>
        <button
          type="button"
          disabled={!jsonl.trim() || busy}
          onClick={verify}
          className="rounded-lg bg-blue-700 px-4 py-2 font-medium text-white hover:bg-blue-800 disabled:opacity-50"
        >
          Verify chain
        </button>
      </fieldset>
      {error && (
        <p role="alert" className="mt-3 text-red-700 dark:text-red-300">
          {error}
        </p>
      )}
      <div role="status" className="space-y-2 break-words">
        {busy && <p className="mt-3">Processing journal…</p>}
        {result?.valid === true && (
          <>
            <span className="mt-3 inline-block rounded bg-green-100 px-2 py-1 font-medium text-green-800">
              Valid chain
            </span>
            <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1">
              <dt>Transfer ID</dt>
              <dd>{result.transfer_id}</dd>
              <dt>Event count</dt>
              <dd>{result.event_count}</dd>
              <dt>Head hash</dt>
              <dd className="break-all font-mono">{result.head_hash}</dd>
              <dt>Clock sources</dt>
              <dd>{result.clock_sources.join(', ')}</dd>
            </dl>
          </>
        )}
        {result?.valid === false && (
          <>
            <span className="mt-3 inline-block rounded bg-red-100 px-2 py-1 font-medium text-red-800">
              Invalid chain
            </span>
            <p>{result.error}</p>
          </>
        )}
      </div>
    </details>
  );
}
