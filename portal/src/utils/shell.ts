// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

/** Quote a value so a POSIX shell reads it literally: no expansion, no command substitution. */
export function shellQuote(value: string): string {
  return `'${value.replace(/'/g, `'\\''`)}'`;
}
