// Ports the single-root Next.js lint patch (patches/README.md) to a new exact
// Next.js version: package.json, the scoped override, the patch entry and file,
// and the lint-toolchain version check. pnpm then proves the patch applies and
// `test:lint-toolchain` checks the result.
//
//   pnpm run port:next-patch <version>
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, readFileSync, renameSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const PLUGIN = '@next/eslint-plugin-next';
const VERSION = /^\d+\.\d+\.\d+$/;
const PATCHED = /^  '@next\/eslint-plugin-next@(\d+\.\d+\.\d+)': patches\/@next__eslint-plugin-next@\1\.patch$/m;

export const patchFile = (version) => `patches/@next__eslint-plugin-next@${version}.patch`;

/** The exact plugin version the patch currently applies to. */
export function currentPatchedVersion(workspace) {
  const match = PATCHED.exec(workspace);
  if (!match) throw new Error(`pnpm-workspace.yaml has no patchedDependencies entry for ${PLUGIN}`);
  return match[1];
}

function replaceOnce(text, before, after, file) {
  const count = text.split(before).length - 1;
  if (count !== 1) throw new Error(`${file}: expected exactly one ${JSON.stringify(before)}, found ${count}`);
  return text.replace(before, after);
}

export function portWorkspace(text, from, to) {
  const override = (version) => `'${PLUGIN}@${version}>fast-glob': '-'`;
  const entry = (version) => `'${PLUGIN}@${version}': ${patchFile(version)}`;
  const withOverride = replaceOnce(text, override(from), override(to), 'pnpm-workspace.yaml');
  return replaceOnce(withOverride, entry(from), entry(to), 'pnpm-workspace.yaml');
}

/** Moves `next` and `eslint-config-next` together; either may already be on `to`. */
export function portPackageJson(text, from, to) {
  const manifest = JSON.parse(text);
  for (const [section, name] of [['dependencies', 'next'], ['devDependencies', 'eslint-config-next']]) {
    const version = manifest[section]?.[name];
    if (version !== from && version !== to) throw new Error(`package.json: ${name} is ${version}, expected ${from} or ${to}`);
    manifest[section][name] = to;
  }
  return `${JSON.stringify(manifest, null, 2)}\n`;
}

export function portToolchainCheck(text, from, to) {
  const assertion = (version) => `assert.equal(pluginRequire('../package.json').version, '${version}');`;
  return replaceOnce(text, assertion(from), assertion(to), 'scripts/lint-toolchain.checks.mjs');
}

function fail(message) {
  console.error(`\nport-next-lint-patch: ${message}`);
  process.exit(1);
}

function run(command, args, cwd) {
  console.log(`\n$ ${command} ${args.join(' ')}`);
  return spawnSync(command, args, { cwd, stdio: 'inherit' }).status === 0;
}

function main() {
  const root = fileURLToPath(new URL('..', import.meta.url));
  const to = process.argv[2];
  if (!VERSION.test(to ?? '')) fail('usage: pnpm run port:next-patch <version>, for example 16.5.3');

  const files = { workspace: 'pnpm-workspace.yaml', manifest: 'package.json', check: 'scripts/lint-toolchain.checks.mjs' };
  const read = (file) => readFileSync(join(root, file), 'utf8');
  const from = currentPatchedVersion(read(files.workspace));
  if (from === to) fail(`the patch already targets ${PLUGIN}@${to}`);
  if (!existsSync(join(root, patchFile(from)))) fail(`missing ${patchFile(from)}`);

  const touched = [...Object.values(files), 'pnpm-lock.yaml', 'patches'];
  const dirty = execFileSync('git', ['status', '--porcelain', '--', ...touched], { cwd: root, encoding: 'utf8' }).trim();
  if (dirty) fail(`commit or stash these changes first, so the port can be undone cleanly:\n${dirty}`);

  let dependencies;
  try {
    dependencies = JSON.parse(execFileSync('pnpm', ['view', `${PLUGIN}@${to}`, 'dependencies', '--json'], { cwd: root, encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }) || '{}');
  } catch {
    fail(`could not read ${PLUGIN}@${to} from the npm registry; check the version exists.`);
  }
  if (!dependencies['fast-glob']) {
    fail(`${PLUGIN}@${to} no longer depends on fast-glob. Remove the patch, its override, and the patch file instead of porting (see patches/README.md).`);
  }
  console.log(`${PLUGIN}@${to} still pins fast-glob ${dependencies['fast-glob']}; porting the patch from ${from}.`);

  writeFileSync(join(root, files.workspace), portWorkspace(read(files.workspace), from, to));
  writeFileSync(join(root, files.manifest), portPackageJson(read(files.manifest), from, to));
  writeFileSync(join(root, files.check), portToolchainCheck(read(files.check), from, to));
  renameSync(join(root, patchFile(from)), join(root, patchFile(to)));

  const undo = `Undo from dashboard/ with: git restore -- ${touched.join(' ')} && git clean -f -- patches`;
  if (!run('pnpm', ['install'], root)) {
    fail(`pnpm could not apply the patch to ${PLUGIN}@${to}. Review dist/utils/get-root-dirs.js in that version and update the patch by hand. ${undo}`);
  }
  if (!run('pnpm', ['run', 'test:lint-toolchain'], root)) fail(`the lint-toolchain checks failed on ${to}. ${undo}`);
  console.log(`\nPorted the lint patch from ${from} to ${to}. Next: pnpm run check, then commit the dashboard changes.`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) main();
