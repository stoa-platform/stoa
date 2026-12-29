// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { useState } from 'react';

/** A secret, hidden until the user asks to see it. */
export function SecretText({ value, label }: { value: string; label: string }) {
  const [visible, setVisible] = useState(false);
  return (
    <>
      <span className="break-all">{visible ? value : '••••••••'}</span>{' '}
      <button
        type="button"
        onClick={() => setVisible(!visible)}
        aria-label={`${visible ? 'Hide' : 'Show'} ${label}`}
        className="text-xs font-sans font-medium underline"
      >
        {visible ? 'Hide' : 'Show'}
      </button>
    </>
  );
}
