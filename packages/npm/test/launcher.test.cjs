'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const { spawnSync } = require('node:child_process');
const { mkdtempSync, cpSync, rmSync, readFileSync, writeFileSync, existsSync } = require('node:fs');
const { tmpdir } = require('node:os');
const { join, resolve } = require('node:path');

const root = resolve(__dirname, '..');
const launcher = join(root, 'bin', 'shotcache.cjs');
const run = (args, options = {}) => spawnSync(process.execPath, [launcher, ...args], {
  encoding: 'utf8', timeout: 30000, ...options
});

test('launches the bundled exact version', () => {
  const result = run(['--version']);
  assert.equal(result.status, 0, result.stderr);
  assert.equal(result.stdout.trim(), require('../package.json').version);
});
test('help exposes 0.3 commands; CLI errors retain exit code', () => {
  const result = run(['--help']);
  assert.equal(result.status, 0, result.stderr);
  for (const cmd of ['comfy-import', 'dashboard', 'cache-pack', 'cache-evict']) {
    assert.ok(result.stdout.includes(cmd), cmd);
  }
  assert.equal(run(['not-a-command']).status, 2);
});
test('missing explicit Python fails with actionable diagnostic', () => {
  const result = run(['--version'], {env: {...process.env, SHOTCACHE_PYTHON: join(tmpdir(), 'shotcache-missing-python-executable')}});
  assert.equal(result.status, 1);
  assert.match(result.stderr, /Python 3\.11 or later is required/);
});
test('keeps cwd and literal unusual path arguments; returns real JSON', () => {
  const cwd = mkdtempSync(join(tmpdir(), 'shotcache npm test '));
  try {
    const workflow = 'workflow with spaces & literals.json';
    writeFileSync(join(cwd, workflow), JSON.stringify({
      '4': {class_type: 'EmptyImage', inputs: {width: 32, height: 32, batch_size: 1}},
      '7': {class_type: 'SaveImage', inputs: {images: ['4', 0], filename_prefix: 'test'}}
    }));
    const result = run(['comfy-inspect', workflow, '--json'], {cwd});
    assert.equal(result.status, 0, result.stderr);
    assert.ok(JSON.parse(result.stdout));
    const imported = run(['comfy-import', workflow, 'project with spaces', '--runtime', 'test-runtime'], {cwd});
    assert.equal(imported.status, 0, imported.stderr || imported.stdout);
    assert.ok(existsSync(join(cwd, 'project with spaces', 'shotcache.json')));
  } finally { rmSync(cwd, {recursive: true, force: true}); }
});
test('rejects a corrupt embedded wheel before Python launch', () => {
  const cwd = mkdtempSync(join(tmpdir(), 'shotcache corrupt wheel '));
  try {
    for (const name of ['bin', 'wheel', 'wheel.json', 'package.json']) cpSync(join(root, name), join(cwd, name), {recursive: true});
    const metadata = JSON.parse(readFileSync(join(cwd, 'wheel.json'), 'utf8'));
    writeFileSync(join(cwd, 'wheel', metadata.filename), 'corrupt');
    const result = spawnSync(process.execPath, [join(cwd, 'bin', 'shotcache.cjs'), '--version'], {encoding: 'utf8'});
    assert.equal(result.status, 1);
    assert.match(result.stderr, /integrity verification/);
  } finally { rmSync(cwd, {recursive: true, force: true}); }
});
