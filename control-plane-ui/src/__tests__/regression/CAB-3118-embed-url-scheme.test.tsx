import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { createAuthMock } from '../../test/helpers';
import { useAuth } from '../../contexts/AuthContext';
import { GrafanaEmbed } from '../../pages/GrafanaEmbed';
import { isAllowedEmbedUrl } from '../../utils/navigation';

vi.mock('../../contexts/AuthContext', () => ({
  useAuth: vi.fn(),
}));

vi.mock('../../config', () => ({
  config: {
    app: { baseDomain: 'gostoa.dev' },
    services: {
      grafana: {
        url: '/grafana/',
      },
    },
  },
}));

const mockSearchParams = new URLSearchParams();
vi.mock('react-router-dom', () => ({
  useSearchParams: () => [mockSearchParams],
}));

vi.mock('../../hooks/useServiceHealth', () => ({
  useServiceHealth: () => ({ status: 'available', retry: vi.fn() }),
}));

const SCRIPT_SCHEME_URL = 'javascript://grafana.gostoa.dev/%0aalert(1)';

describe('regression/CAB-3118', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(useAuth).mockReturnValue(createAuthMock('cpi-admin'));
    mockSearchParams.delete('url');
  });

  it.each([
    SCRIPT_SCHEME_URL,
    'data://localhost/x',
    'ftp://grafana.gostoa.dev/x',
    'vbscript://localhost/x',
  ])('rejects non-http(s) scheme on an allowed host: %s', (url) => {
    expect(isAllowedEmbedUrl(url)).toBe(false);
  });

  it.each([
    'https://grafana.gostoa.dev/d/abc',
    'https://prometheus.gostoa.dev/graph',
    'http://localhost:3000/d/abc',
    '/grafana/d/stoa-gateway-overview',
    '/prometheus/graph',
  ])('still allows http(s) and known relative embed URLs: %s', (url) => {
    expect(isAllowedEmbedUrl(url)).toBe(true);
  });

  it('falls back to the configured Grafana URL when ?url= uses a non-http(s) scheme', () => {
    mockSearchParams.set('url', SCRIPT_SCHEME_URL);
    render(<GrafanaEmbed />);
    const iframe = screen.getByTitle('STOA Observability - Grafana');
    expect(iframe).toHaveAttribute('src', '/grafana/');
  });
});
