#!/usr/bin/env node
'use strict';

const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { join, resolve } = require('node:path');
const { spawn, spawnSync } = require('node:child_process');
const { constants } = require('node:os');

const root = resolve(__dirname, '..');
const version = require(join(root, 'package.json')).version;
const probe = 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)';
const invoke = [
  'import sys',
  'sys.path.insert(0, sys.argv.pop(1))',
  'from shotcache.cli import main',
  'sys.exit(main())'
].join('; ');

function findPython() {
  // An explicit interpreter path is not parsed as a shell command or as flags.
  const candidates = process.env.SHOTCACHE_PYTHON
    ? [[process.env.SHOTCACHE_PYTHON, []]]
    : process.platform === 'win32'
      ? [['python', []], ['python3', []], ['py', ['-3']]]
      : [['python3', []], ['python', []]];
  for (const [command, args] of candidates) {
    const result = spawnSync(command, [...args, '-I', '-S', '-B', '-c', probe], {
      stdio: 'ignore', timeout: 5000, windowsHide: true, shell: false
    });
    if (result.status === 0) return { command, args };
  }
  throw new Error('Python 3.11 or later is required. Install Python or set SHOTCACHE_PYTHON to the interpreter path.');
}

function verifiedWheel() {
  const metadata = JSON.parse(readFileSync(join(root, 'wheel.json'), 'utf8'));
  const filename = `shotcache-${version}-py3-none-any.whl`;
  if (metadata.filename !== filename || !/^[a-f0-9]{64}$/.test(metadata.sha256)) {
    throw new Error('Bundled wheel metadata does not match the npm package version.');
  }
  const path = join(root, 'wheel', filename);
  const hash = createHash('sha256').update(readFileSync(path)).digest('hex');
  if (hash !== metadata.sha256) {
    throw new Error('Bundled ShotCache wheel failed integrity verification. Reinstall the npm package.');
  }
  return path;
}

function main() {
  const wheel = verifiedWheel();
  const { command, args } = findPython();
  // The wheel contains only Python code and has no runtime dependencies.
  // Run it directly under isolated Python, without global pip installs.
  const child = spawn(command, [...args, '-I', '-S', '-B', '-c', invoke, wheel, ...process.argv.slice(2)], {
    stdio: 'inherit', shell: false
  });
  // Preserve CLI exit codes and forward process-directed termination signals.
  const signals = process.platform === 'win32' ? ['SIGINT', 'SIGTERM'] : ['SIGINT', 'SIGTERM', 'SIGHUP'];
  const handlers = new Map();
  for (const signal of signals) {
    const handler = () => {
      if (child.exitCode === null && child.signalCode === null) child.kill(signal);
    };
    handlers.set(signal, handler);
    process.on(signal, handler);
  }
  const cleanup = () => {
    for (const [signal, handler] of handlers) process.removeListener(signal, handler);
  };
  child.once('error', error => {
    cleanup();
    console.error(`shotcache: could not launch Python: ${error.message}`);
    process.exitCode = 1;
  });
  child.once('exit', (code, signal) => {
    cleanup();
    process.exitCode = code ?? (128 + (constants.signals[signal] || 0));
  });
}

try {
  main();
} catch (error) {
  console.error(`shotcache: ${error.message}`);
  process.exitCode = 1;
}
