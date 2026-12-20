// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { describe, expect, it, vi } from 'vitest';
import { getStatusColor } from '../../services/usage';
import { LIFECYCLE_TRANSITIONS, getAvailableTransitions } from '../../services/governance';

vi.mock('../../services/api', () => ({ apiClient: {} }));
vi.mock('../../services/apiSubscriptions', () => ({ apiSubscriptionsService: {} }));

describe('regression/CAB-3124', () => {
  describe('getStatusColor', () => {
    it.each<[string, string]>([
      ['success', 'emerald'],
      ['error', 'red'],
      ['timeout', 'amber'],
      ['', 'gray'],
      ['SUCCESS', 'gray'],
      ['unknown', 'gray'],
    ])('maps %j to %s', (status, expected) => {
      expect(getStatusColor(status)).toBe(expected);
    });
  });

  describe('getAvailableTransitions', () => {
    it('offers only Publish from draft, with approval', () => {
      expect(getAvailableTransitions('draft')).toEqual([
        { from: 'draft', to: 'published', label: 'Publish', requiresApproval: true },
      ]);
    });

    it('offers only Deprecate from published, without approval', () => {
      expect(getAvailableTransitions('published')).toEqual([
        { from: 'published', to: 'deprecated', label: 'Deprecate', requiresApproval: false },
      ]);
    });

    it('offers only Restore from deprecated, with approval', () => {
      expect(getAvailableTransitions('deprecated')).toEqual([
        { from: 'deprecated', to: 'published', label: 'Restore', requiresApproval: true },
      ]);
    });
  });

  describe('LIFECYCLE_TRANSITIONS', () => {
    it('has no transition from a status to itself', () => {
      expect(LIFECYCLE_TRANSITIONS.length).toBeGreaterThan(0);
      for (const transition of LIFECYCLE_TRANSITIONS) {
        expect(transition.to).not.toBe(transition.from);
      }
    });
  });
});
