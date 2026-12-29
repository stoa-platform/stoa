import { execFileSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { afterEach, beforeEach, expect, it } from 'vitest';

const SCRIPT = path.resolve(__dirname, '../../../docker-entrypoint.d/19-envsubst-custom.sh');
const KEY = 'VITE_ENABLE_ADVANCED_SCREENS';
let root: string;

beforeEach(() => {
  root = fs.mkdtempSync(path.join(os.tmpdir(), 'console-entrypoint-'));
});
afterEach(() => fs.rmSync(root, { recursive: true, force: true }));

/** Runs the "Runtime config" step of the entrypoint, with its output moved to a temporary folder. */
function publish(value?: string): string {
  const step = fs.readFileSync(SCRIPT, 'utf8').split(/^# (?=\d\. )/m)[2];
  expect(step).toContain('runtime-config.js');
  const env: NodeJS.ProcessEnv = { ...process.env };
  delete env[KEY];
  if (value !== undefined) env[KEY] = value;
  execFileSync('sh', ['-ec', `# ${step.replaceAll('/usr/share/nginx/html', root)}`], {
    env,
    stdio: 'pipe',
  });
  return fs.readFileSync(path.join(root, 'runtime-config.js'), 'utf8');
}

it.each([
  [undefined, ''],
  ['', ''],
  ['true', 'true'],
  ['false', 'false'],
  ['TRUE', 'false'],
  ['yes', 'false'],
  ['true", OTHER: "1', 'false'],
])('publishes the advanced screens flag %j as "%s"', (value, expected) => {
  const lines = publish(value).split('\n');
  expect(lines.filter((line) => line.includes(KEY))).toEqual([`  ${KEY}: "${expected}",`]);
});
