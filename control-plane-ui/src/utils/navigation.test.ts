import { describe, it, expect } from 'vitest';
import { observabilityPath, logsPath, isAllowedEmbedUrl, isHttpUrl } from './navigation';

describe('observabilityPath', () => {
  it('returns base path without target URL', () => {
    expect(observabilityPath()).toBe('/observability');
  });

  it('returns path with encoded target URL', () => {
    expect(observabilityPath('https://grafana.gostoa.dev/d/abc')).toBe(
      '/observability/grafana?url=https%3A%2F%2Fgrafana.gostoa.dev%2Fd%2Fabc'
    );
  });
});

describe('logsPath', () => {
  it('returns base path without target URL', () => {
    expect(logsPath()).toBe('/logs');
  });

  it('returns path with encoded target URL', () => {
    expect(logsPath('https://grafana.gostoa.dev/explore')).toBe(
      '/logs?url=https%3A%2F%2Fgrafana.gostoa.dev%2Fexplore'
    );
  });
});

describe('isAllowedEmbedUrl', () => {
  it('allows grafana.gostoa.dev', () => {
    expect(isAllowedEmbedUrl('https://grafana.gostoa.dev/d/abc')).toBe(true);
  });

  it('allows prometheus.gostoa.dev', () => {
    expect(isAllowedEmbedUrl('https://prometheus.gostoa.dev/graph')).toBe(true);
  });

  it('allows localhost', () => {
    expect(isAllowedEmbedUrl('http://localhost:3000/d/abc')).toBe(true);
  });

  it('rejects external URLs', () => {
    expect(isAllowedEmbedUrl('https://evil.com/steal')).toBe(false);
  });

  it('allows known relative observability embed paths', () => {
    expect(isAllowedEmbedUrl('/grafana/d/stoa-gateway-overview')).toBe(true);
    expect(isAllowedEmbedUrl('/prometheus/graph')).toBe(true);
  });

  it('rejects protocol-relative embed URLs', () => {
    expect(isAllowedEmbedUrl('//evil.example/d/stoa')).toBe(false);
  });

  it('rejects unknown relative embed paths', () => {
    expect(isAllowedEmbedUrl('/not-grafana/dashboard')).toBe(false);
  });

  it('rejects non-relative invalid URLs', () => {
    expect(isAllowedEmbedUrl('javascript:alert(1)')).toBe(false);
  });
});

describe('isHttpUrl', () => {
  it.each(['https://docs.example.com/openapi.json', 'http://gateway:8080', 'HTTPS://Example.com'])(
    'accepts %s',
    (url) => {
      expect(isHttpUrl(url)).toBe(true);
    }
  );

  it.each([
    'javascript:alert(1)',
    ' java\nscript:alert(1)',
    'data:text/html,x',
    'file:///etc/hosts',
    'gateway:8080',
    '//docs.example.com/openapi.json',
    '/openapi.json',
    '',
    null,
    undefined,
  ])('rejects %j', (url) => {
    expect(isHttpUrl(url)).toBe(false);
  });
});
