// regression for CAB-3232
import assert from 'node:assert';
import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { describe, it } from 'node:test';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const SOURCE_SCRIPT = path.join(__dirname, 'generate-audit.js');

describe('regression/CAB-3232', () => {
  it('counts flaky tests as passed in feature coverage table', () => {
    const tempDir = fs.mkdtempSync(path.join(os.tmpdir(), 'cab-3232-'));
    try {
      const scriptsDir = path.join(tempDir, 'scripts');
      const reportsDir = path.join(tempDir, 'reports');
      fs.mkdirSync(scriptsDir, { recursive: true });
      fs.mkdirSync(reportsDir, { recursive: true });

      fs.writeFileSync(
        path.join(tempDir, 'package.json'),
        JSON.stringify({ type: 'commonjs' }),
      );
      const tempScript = path.join(scriptsDir, 'generate-audit.js');
      fs.copyFileSync(SOURCE_SCRIPT, tempScript);

      const results = {
        stats: {
          expected: 1,
          unexpected: 0,
          flaky: 1,
          skipped: 0,
          duration: 1000,
        },
        suites: [
          {
            title: 'a.feature',
            file: 'a.feature',
            specs: [
              {
                title: 'expected passing scenario',
                tests: [
                  {
                    projectName: 'chromium',
                    expectedStatus: 'passed',
                    status: 'expected',
                    results: [{ status: 'passed' }],
                  },
                ],
              },
              {
                title: 'flaky passing on retry scenario',
                tests: [
                  {
                    projectName: 'chromium',
                    expectedStatus: 'passed',
                    status: 'flaky',
                    results: [{ status: 'failed' }, { status: 'passed' }],
                  },
                ],
              },
            ],
          },
        ],
      };

      fs.writeFileSync(
        path.join(reportsDir, 'results.json'),
        JSON.stringify(results, null, 2),
      );

      execFileSync(process.execPath, [tempScript], {
        cwd: tempDir,
        encoding: 'utf-8',
      });

      const reportPath = path.join(reportsDir, 'audit-report.md');
      const report = fs.readFileSync(reportPath, 'utf-8');
      assert.ok(
        report.includes('| a | 2 | 2 | 0 | 100% |'),
        `Expected report to include "| a | 2 | 2 | 0 | 100% |", got:\n${report}`,
      );
    } finally {
      fs.rmSync(tempDir, { recursive: true, force: true });
    }
  });
});
