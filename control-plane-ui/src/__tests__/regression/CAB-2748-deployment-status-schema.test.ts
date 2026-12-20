// Copyright 2026 STOA Platform Authors
// SPDX-License-Identifier: Apache-2.0

import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it } from 'vitest';

const srcDir = join(__dirname, '..', '..');

describe('regression/CAB-2748', () => {
  it('keeps the duplicate deployment status summary out of the local types', () => {
    const source = readFileSync(join(srcDir, 'types/index.ts'), 'utf8');

    expect(source).not.toMatch(/\b(?:interface|type)\s+DeploymentStatusSummary\b/);
  });

  it('returns the generated deployment status summary from the API service', () => {
    const source = readFileSync(join(srcDir, 'services/api.ts'), 'utf8');

    expect(source).toMatch(
      /\bgetDeploymentStatusSummary\(\):\s*Promise<Schemas\['DeploymentStatusSummary'\]>/
    );
  });

  it('uses the generated deployment status summary for the gateway deployment response', () => {
    const source = readFileSync(join(srcDir, 'services/api/gatewayDeployments.ts'), 'utf8');

    expect(source).toMatch(
      /\bgetStatusSummary\(\):\s*Promise<Schemas\['DeploymentStatusSummary'\]>/
    );
    expect(source).toMatch(/\bhttpClient\.get<Schemas\['DeploymentStatusSummary'\]>/);
  });
});
