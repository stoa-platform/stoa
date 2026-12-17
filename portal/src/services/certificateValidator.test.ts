import { http, HttpResponse } from 'msw';
import { setupServer } from 'msw/node';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { setAccessToken } from './api';
import { uploadCertificate, validateCertificate } from './certificateValidator';

const server = setupServer();
const success = { valid: true, certificate: null, errors: [], warnings: [] };
const upload = () => uploadCertificate(new File(['pem'], 'cert.pem'));

describe('regression/CAB-2768', () => {
  beforeAll(() => server.listen({ onUnhandledRequest: 'error' }));
  afterEach(() => {
    setAccessToken(null);
    server.resetHandlers();
  });
  afterAll(() => server.close());

  it('sends the session bearer token with both JSON and multipart requests', async () => {
    setAccessToken('session');
    server.use(
      http.post('*/v1/certificates/validate', async ({ request }) => {
        expect(request.headers.get('authorization')).toBe('Bearer session');
        expect(await request.json()).toEqual({ pem_data: 'pem' });
        return HttpResponse.json(success);
      }),
      http.post('*/v1/certificates/upload', ({ request }) => {
        expect(request.headers.get('authorization')).toBe('Bearer session');
        expect(request.headers.get('content-type')).toContain('multipart/form-data');
        return HttpResponse.json(success);
      })
    );

    expect(await validateCertificate('pem')).toEqual(success);
    expect(await upload()).toEqual(success);
  });

  it.each([
    [401, 'Not authenticated'],
    [413, 'Certificate too large'],
  ] as const)('reports HTTP %i for pasted and uploaded certificates', async (status, detail) => {
    server.use(
      http.post('*/v1/certificates/:operation', () => HttpResponse.json({ detail }, { status }))
    );
    const failure = { ...success, valid: false, errors: [detail] };
    expect(await validateCertificate('pem')).toEqual(failure);
    expect(await upload()).toEqual(failure);
  });
});
