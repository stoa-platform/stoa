import type { TestResult } from '@playwright/test/reporter';
export const composeChecks = ['viewer sign-in', 'catalog identity and dev deployment', 'application creation',
  'plan selection', 'subscription status', 'one-time key', 'gateway status', 'private evidence verification'] as const;
export function lastComposeCheck(annotations: TestResult['annotations']) {
  const last = annotations.filter(a => a.type === 'compose-check').at(-1)?.description;
  return composeChecks.find(check => check === last) ?? 'console publication';
}
// Only report fixed checkpoints. Playwright errors and action arguments can include credentials.
export default class ComposeReporter {
  onTestEnd(_: unknown, result: TestResult) {
    if (result.status !== 'passed' && result.status !== 'skipped') console.error('Compose failed at', lastComposeCheck(result.annotations));
  }
}
