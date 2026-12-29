'use strict';
const { readFileSync, mkdirSync, writeFileSync } = require('node:fs');
const { createHash } = require('node:crypto');
const { basename, join } = require('node:path');

const input = process.argv[2];
const metadata = require('./wheel.json');
const version = require('./package.json').version;
if (!input || basename(input) !== `shotcache-${version}-py3-none-any.whl` || basename(input) !== metadata.filename) {
  throw new Error('Supply the exact ShotCache release wheel for this package version.');
}
const contents = readFileSync(input);
if (createHash('sha256').update(contents).digest('hex') !== metadata.sha256) {
  throw new Error('Wheel checksum does not match wheel.json.');
}
mkdirSync(join(__dirname, 'wheel'), {recursive: true});
writeFileSync(join(__dirname, 'wheel', metadata.filename), contents);
console.log('Verified and staged ' + metadata.filename);
