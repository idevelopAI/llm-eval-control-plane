import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { bullet, compareUpload, manifestHash, releaseRecord } from './deploy-demo.mjs';
import { currentPatchedVersion, patchFile, portPackageJson, portToolchainCheck, portWorkspace } from './port-next-lint-patch.mjs';

const dashboard = fileURLToPath(new URL('..', import.meta.url));
const read = (path) => readFileSync(join(dashboard, path), 'utf8');
const sha256 = (text) => createHash('sha256').update(text).digest('hex');

test('the port reads the patched version and round-trips the workspace', () => {
  const workspace = read('pnpm-workspace.yaml');
  const current = currentPatchedVersion(workspace);
  const ported = portWorkspace(workspace, current, '99.1.2');
  assert.equal(currentPatchedVersion(ported), '99.1.2');
  assert.match(ported, /'@next\/eslint-plugin-next@99\.1\.2>fast-glob': '-'/);
  assert.match(ported, new RegExp(`'@next/eslint-plugin-next@99\\.1\\.2': ${patchFile('99.1.2').replaceAll('.', '\\.')}`));
  assert.doesNotMatch(ported, new RegExp(current.replaceAll('.', '\\.')));
  assert.equal(portWorkspace(ported, '99.1.2', current), workspace);
  assert.throws(() => portWorkspace(workspace, '1.0.0', '1.0.1'), /expected exactly one/);
});

test('the port moves next and eslint-config-next together', () => {
  const manifest = read('package.json');
  const current = currentPatchedVersion(read('pnpm-workspace.yaml'));
  const ported = JSON.parse(portPackageJson(manifest, current, '99.1.2'));
  assert.equal(ported.dependencies.next, '99.1.2');
  assert.equal(ported.devDependencies['eslint-config-next'], '99.1.2');
  assert.equal(portPackageJson(portPackageJson(manifest, current, '99.1.2'), '99.1.2', current), manifest);

  const dependabotBranch = JSON.parse(manifest);
  dependabotBranch.dependencies.next = '99.1.2';
  assert.equal(JSON.parse(portPackageJson(JSON.stringify(dependabotBranch), current, '99.1.2')).devDependencies['eslint-config-next'], '99.1.2');
  assert.throws(() => portPackageJson(manifest, '1.0.0', '1.0.1'), /expected 1\.0\.0 or 1\.0\.1/);
});

test('the port updates the exact-version lint-toolchain assertion', () => {
  const checks = read('scripts/lint-toolchain.checks.mjs');
  const current = currentPatchedVersion(read('pnpm-workspace.yaml'));
  assert.match(portToolchainCheck(checks, current, '99.1.2'), /version, '99\.1\.2'\);/);
  assert.throws(() => portToolchainCheck(checks, '1.0.0', '1.0.1'), /expected exactly one/);
});

test('the manifest hash matches the shell formula used by earlier release records', () => {
  // printf '%s\0%s\n' <path> <sha256> ... | shasum -a 256, over LC_ALL=C sorted paths.
  const records = [
    { path: 'b/c.js', sha256: sha256('beta') },
    { path: 'a.txt', sha256: sha256('alpha') },
  ];
  assert.equal(manifestHash(records), 'af9d6094fc8694ff8a28d0d3d11d57e8e5b1cb4979a0e5debb12649b5f187d7d');
});

test('the upload comparison allows empty directories but no other difference', () => {
  const dryRun = {
    framework: { name: 'Other' },
    files: [
      { path: '_next/build-id', mode: 0o40755 },
      { path: 'index.html', mode: 0o100644 },
      { path: 'vercel.json', mode: 0o100644 },
    ],
  };
  assert.deepEqual(compareUpload(dryRun, ['index.html', 'vercel.json']), {
    framework: 'Other', extra: [], missing: [], emptyDirectories: ['_next/build-id'],
  });
  const mismatch = compareUpload(dryRun, ['index.html', 'favicon.svg']);
  assert.deepEqual([mismatch.extra, mismatch.missing], [['vercel.json'], ['favicon.svg']]);
});

test('release-record bullets wrap at 80 columns with a two-space indent', () => {
  const lines = bullet('word '.repeat(60).trim()).split('\n');
  assert.ok(lines.length > 1);
  assert.ok(lines.every((line) => line.length <= 80));
  assert.ok(lines[0].startsWith('- ') && lines.slice(1).every((line) => /^ {2}\S/.test(line)));

  const record = releaseRecord({
    date: '2026-12-17', title: 'Example', origins: ['https://a.example', 'https://b.example'], commit: 'abc1234', tree: '12345678',
    deploymentId: 'dpl_new', rollbackId: 'dpl_old', cliVersion: '65.8.0', emptyDirectories: ['_next/x'], fileCount: 61,
    byteCount: 1559735, publicFileCount: 60, manifest: 'f'.repeat(64), iconHref: '/favicon.svg?v=2', dashboardTests: '298',
  });
  assert.match(record, /^### Current release — 2026-12-17 \(Example\)\n/);
  for (const fact of ['`dpl_new`', '`dpl_old`', '1,559,735 bytes', 'All 60 public files', 'f'.repeat(64), '298 dashboard tests', 'empty `_next/<build-id>/`']) {
    assert.ok(record.replace(/\n {2}/g, ' ').includes(fact), fact);
  }
  assert.ok(record.split('\n').every((line) => line.length <= 80));
});
