// regression for CAB-3236
import { describe, it } from 'node:test';
import assert from 'node:assert/strict';
import ComposeReporter from './compose-reporter.ts';

describe('regression/CAB-3236', () => {
  it('does not log an error when test status is skipped', (t) => {
    const errorMock = t.mock.method(console, 'error', () => {});
    const reporter = new ComposeReporter();

    reporter.onTestEnd({}, { status: 'skipped', annotations: [] });

    assert.equal(errorMock.mock.callCount(), 0);
  });

  it('logs exactly one error when test status is failed', (t) => {
    const errorMock = t.mock.method(console, 'error', () => {});
    const reporter = new ComposeReporter();

    reporter.onTestEnd(
      {},
      {
        status: 'failed',
        annotations: [{ type: 'compose-check', description: 'gateway status' }],
      },
    );

    assert.equal(errorMock.mock.callCount(), 1);
    assert.deepEqual(errorMock.mock.calls[0].arguments, ['Compose failed at', 'gateway status']);
  });
});
