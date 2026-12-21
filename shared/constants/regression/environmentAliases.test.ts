import { describe, expect, it } from 'vitest';
import { ENV_COLORS, getEnvColors, getEnvLabel, normalizeEnvironment } from '../environments';

describe('regression/CAB-3198', () => {
  it.each(['constructor', 'CONSTRUCTOR', 'toString', '__proto__', 'valueOf', 'hasOwnProperty'])(
    'falls back to development for %s',
    (env) => {
      expect(normalizeEnvironment(env)).toBe('development');
    }
  );

  it('uses development colors for constructor', () => {
    expect(getEnvColors('constructor')).toEqual(ENV_COLORS.development);
  });

  it('uses the console and portal development labels for constructor', () => {
    expect(getEnvLabel('constructor')).toBe('Development');
    expect(getEnvLabel('constructor', true)).toBe('Sandbox');
  });

  it.each([
    ['Prod', 'production'],
    ['STG', 'staging'],
    ['sandbox', 'development'],
  ])('normalizes %s to %s', (env, expected) => {
    expect(normalizeEnvironment(env)).toBe(expected);
  });
});
