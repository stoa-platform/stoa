import { describe, expect, it } from 'vitest';
import { isAllowedEmbedUrl } from '../../utils/navigation';

describe('regression/CAB-3220', () => {
  it.each([
    '/grafana/../admin/users',
    '/prometheus/../x',
    '/grafana/%2e%2e/admin',
    '/grafana/..\\admin',
  ])('rejects relative path escaping the allowed prefix: %s', (url) => {
    expect(isAllowedEmbedUrl(url)).toBe(false);
  });

  it.each(['/grafana/d/stoa-gateway-overview', '/prometheus/graph'])('still allows %s', (url) => {
    expect(isAllowedEmbedUrl(url)).toBe(true);
  });

  it('still rejects non-allowed relative prefixes', () => {
    expect(isAllowedEmbedUrl('/not-grafana/dashboard')).toBe(false);
  });
});
