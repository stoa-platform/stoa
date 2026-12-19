import { screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import { config } from '../../config';
import * as auth from '../../contexts/AuthContext';
import { AdminProspects } from '../../pages/AdminProspects';
import { createAuthMock, renderWithProviders } from '../../test/helpers';
import { mockProspectsMetrics, mockProspectsResponse } from '../../test/mocks/data';
import { server } from '../../test/mocks/server';

const prospectsUrl = `${config.api.baseUrl}/v1/admin/prospects`;

describe('AdminProspects NPS Score', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  beforeEach(() => {
    vi.spyOn(auth, 'useAuth').mockReturnValue(createAuthMock('cpi-admin'));
  });
  afterEach(() => {
    server.resetHandlers();
    vi.restoreAllMocks();
  });
  afterAll(() => server.close());

  it.each([
    { promoters: 12, passives: 5, detractors: 3, nps_score: 45, expected: '45.0' },
    { promoters: 0, passives: 2, detractors: 1, nps_score: -33.33, expected: '-33.3' },
    { promoters: 0, passives: 1, detractors: 0, nps_score: 0, expected: '0.0' },
    { promoters: 0, passives: 0, detractors: 0, nps_score: 0, expected: '—' },
  ])(
    'displays $expected for $promoters promoters, $passives passives and $detractors detractors',
    async ({ expected, ...nps }) => {
      const no_response =
        mockProspectsMetrics.total_invited - nps.promoters - nps.passives - nps.detractors;
      server.use(
        http.get(prospectsUrl, () => HttpResponse.json(mockProspectsResponse)),
        http.get(`${prospectsUrl}/metrics`, () =>
          HttpResponse.json({ ...mockProspectsMetrics, nps: { ...nps, no_response } })
        )
      );

      renderWithProviders(<AdminProspects />);

      const label = await screen.findByText('NPS Score');
      expect(label.nextElementSibling?.textContent).toBe(expected);
    }
  );
});
