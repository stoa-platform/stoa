// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import type { Consumer } from '../types';

export function isCertificateExpiringSoon(
  consumer: Pick<Consumer, 'certificate_not_after' | 'certificate_status'>,
  nowMs: number
): boolean {
  if (!consumer.certificate_not_after || consumer.certificate_status !== 'active') return false;
  const remainingMs = Date.parse(consumer.certificate_not_after) - nowMs;
  return remainingMs > 0 && remainingMs <= 90 * 86_400_000;
}
