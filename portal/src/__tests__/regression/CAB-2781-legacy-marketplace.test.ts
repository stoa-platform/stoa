// @vitest-environment node
import { existsSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

describe('regression/CAB-2781 legacy marketplace cleanup', () => {
  it('keeps the retired standalone marketplace page directory absent', () => {
    const pages = new URL('../../pages/', import.meta.url);
    expect(existsSync(new URL('marketplace/', pages))).toBe(false);
  });
});
