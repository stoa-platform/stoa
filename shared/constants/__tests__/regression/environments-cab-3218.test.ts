import { describe, it, expect } from 'vitest';
import { ENV_COLORS, normalizeEnvironment, getEnvColors, getEnvLabel } from '../../environments';

describe('regression/CAB-3218', () => {
  describe.each(['constructor', 'toString', 'valueOf', 'hasOwnProperty', '__proto__'])(
    'prototype key %s',
    (key) => {
      it('normalizes to development', () => {
        expect(normalizeEnvironment(key)).toBe('development');
      });
    }
  );

  it('returns development colors and labels for Object.prototype keys', () => {
    expect(getEnvColors('constructor')).toEqual(ENV_COLORS.development);
    expect(getEnvColors('toString')).toEqual(ENV_COLORS.development);
    expect(getEnvLabel('toString')).toBe('Development');
    expect(getEnvLabel('toString', true)).toBe('Sandbox');
    expect(getEnvLabel('constructor')).toBe('Development');
    expect(getEnvLabel('constructor', true)).toBe('Sandbox');
  });

  describe.each([
    { input: 'prod', expected: 'production' },
    { input: 'stg', expected: 'staging' },
    { input: 'sandbox', expected: 'development' },
    { input: 'DEV', expected: 'development' },
    { input: 'development', expected: 'development' },
    { input: 'staging', expected: 'staging' },
    { input: 'production', expected: 'production' },
    { input: 'foo', expected: 'development' },
  ])('existing alias or unknown value $input', ({ input, expected }) => {
    it(`normalizes to ${expected}`, () => {
      expect(normalizeEnvironment(input)).toBe(expected);
    });
  });
});
