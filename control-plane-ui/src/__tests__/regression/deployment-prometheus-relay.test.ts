import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import yaml from 'js-yaml';
import { expect, it } from 'vitest';

interface Manifest {
  kind: string;
  spec: { template: { spec: { containers: { env: { name: string }[] }[] } } };
}

const MANIFESTS = yaml.loadAll(
  readFileSync(join(__dirname, '../../../k8s/deployment.yaml'), 'utf8')
) as Manifest[];

// The deployment pins its image by digest. Images built before nginx stopped relaying /prometheus/
// forward that path to the address in this variable, without any access check.
it('does not give the console image a Prometheus address to relay to', () => {
  const names = MANIFESTS.filter((manifest) => manifest.kind === 'Deployment')
    .flatMap((deployment) => deployment.spec.template.spec.containers)
    .flatMap((container) => container.env.map((variable) => variable.name));

  expect(names).toContain('API_BACKEND_URL');
  expect(names).not.toContain('PROMETHEUS_BACKEND_URL');
});
