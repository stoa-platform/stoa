import type { APIRequestContext } from '@playwright/test';

export async function publishContract(
  request: APIRequestContext,
  gateway: string,
  headers: Record<string, string>,
  spec: Record<string, unknown>,
) {
  const url = `${gateway}/admin/contracts`;
  const key = encodeURIComponent(`${spec.tenant_id}:${spec.name}`);
  const current = await request.get(`${url}/${key}`, { headers });
  const conditional = { ...headers };
  if (current.status() === 404) {
    conditional['If-None-Match'] = '*';
  } else {
    const tag = current.headers()['etag'];
    if (current.status() !== 200 || !tag || !/^"[^"]+"$/.test(tag)) {
      throw new Error(`Cannot read contract ETag (HTTP ${current.status()})`);
    }
    conditional['If-Match'] = tag;
  }
  return request.post(url, { headers: conditional, data: spec });
}
