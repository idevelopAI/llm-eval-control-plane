// Publishes the static demo to Vercel and verifies it, following
// docs/operations/vercel-static-demo.md, then prints the release-record entry.
//
//   VERCEL_SCOPE=<workspace> pnpm run deploy:demo [-- options]
//
//   --dry-run        Check, build, and inspect the upload; deploy nothing.
//   --verify-only    Verify the live site against the existing out/ (no build).
//   --yes            Skip the confirmation before the production deploy.
//   --title <text>   Title for the printed release-record heading.
//
// Environment: VERCEL_SCOPE (required), VERCEL_PROJECT (default
// llm-eval-control-plane-idevelopai), VERCEL_BIN (default `vercel` on PATH).
import { spawn } from 'node:child_process';
import { createHash, randomUUID } from 'node:crypto';
import { readdir, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, relative, sep } from 'node:path';
import { createInterface } from 'node:readline/promises';
import { fileURLToPath } from 'node:url';
import { SITE_ORIGIN } from '../src/site-metadata.ts';

const root = fileURLToPath(new URL('..', import.meta.url));
const outDir = join(root, 'out');
const DIRECTORY_MODE = 0o40755;
const SECURITY_HEADERS = ['content-security-policy', 'x-frame-options', 'x-content-type-options', 'referrer-policy', 'permissions-policy'];
const NOT_FOUND_PATHS = ['/api', '/v1', '/v1/probe', '/.env', '/vercel.json', '/package.json', '/AGENTS.md'];
const PREFLIGHT_PATHS = ['/', '/index.html', '/v1', '/v1/probe', '/api'];
const GRANT_HEADERS = ['access-control-allow-credentials', 'access-control-allow-methods', 'access-control-allow-headers'];

/** Regular files under `dir`, as sorted POSIX paths relative to it. */
export async function listFiles(dir) {
  const entries = await readdir(dir, { recursive: true, withFileTypes: true });
  return entries
    .filter((entry) => entry.isFile())
    .map((entry) => relative(dir, join(entry.parentPath, entry.name)).split(sep).join('/'))
    .sort((a, b) => Buffer.compare(Buffer.from(a), Buffer.from(b)));
}

/**
 * The release record's public-file manifest hash: SHA-256 over sorted
 * `path NUL sha256 LF` records of every file except vercel.json.
 */
export function manifestHash(files) {
  const sorted = [...files].sort((a, b) => Buffer.compare(Buffer.from(a.path), Buffer.from(b.path)));
  const hash = createHash('sha256');
  for (const { path, sha256 } of sorted) hash.update(`${path}\0${sha256}\n`);
  return hash.digest('hex');
}

/** Compares the dry run's upload list with out/; empty directories are allowed. */
export function compareUpload(dryRun, localFiles) {
  const entries = dryRun.files.map((file) => (typeof file === 'string' ? { path: file } : file));
  const directories = entries.filter((entry) => entry.mode === DIRECTORY_MODE).map((entry) => entry.path);
  const uploaded = entries.filter((entry) => entry.mode !== DIRECTORY_MODE).map((entry) => entry.path);
  const local = new Set(localFiles);
  return {
    framework: dryRun.framework?.name ?? null,
    extra: uploaded.filter((path) => !local.has(path)),
    missing: localFiles.filter((path) => !uploaded.includes(path)),
    emptyDirectories: directories.filter((dir) => !uploaded.some((path) => path.startsWith(`${dir}/`))),
  };
}

/** Wraps one Markdown bullet at 80 columns with a two-space continuation indent. */
export function bullet(text, width = 80) {
  const lines = [];
  let line = '-';
  for (const word of text.split(/\s+/)) {
    const candidate = `${line} ${word}`;
    if (candidate.length > width && line !== '-' && line.trim() !== '') {
      lines.push(line);
      line = `  ${word}`;
    } else {
      line = candidate;
    }
  }
  return [...lines, line].join('\n');
}

export function releaseRecord(facts) {
  const origins = facts.origins.map((origin) => `<${origin}/>`);
  const emptyDirs = facts.emptyDirectories.length > 0 ? ', `vercel.json`, and the empty `_next/<build-id>/` directory' : ' and `vercel.json`';
  const tests = facts.dashboardTests ? `${facts.dashboardTests} dashboard tests` : 'dashboard tests';
  return [
    `### Current release — ${facts.date} (${facts.title})`,
    '',
    bullet(`Production URL: ${origins[0]}; the original ${origins.slice(1).join(', ')} serves the same deployment.`),
    bullet(`Dashboard source: \`main\` at \`${facts.commit}\` (tree \`${facts.tree}\`). TODO: describe what changed for the demo.`),
    bullet(`Deployment: \`${facts.deploymentId}\`, Ready / Production. Published with Vercel CLI ${facts.cliVersion} after an upload dry run that listed only the static export${emptyDirs} under the \`Other\` framework. The preceding verified deployment, \`${facts.rollbackId}\`, remains the rollback target.`),
    bullet(`Artifact: ${facts.fileCount} regular files / ${facts.byteCount.toLocaleString('en-US')} bytes, including \`vercel.json\`.`),
    bullet(`All ${facts.publicFileCount} public files matched the local export byte-for-byte on the short origin. Public-file manifest SHA-256: \`${facts.manifest}\`.`),
    bullet(`On both origins: root HTML matched the export and links \`${facts.iconHref}\`, which returns the exported icon; \`noindex\`, \`private, no-store, max-age=0\`, and all five security headers were present and no cookie was set. Reads of ${NOT_FOUND_PATHS.map((path) => `\`${path}\``).join(', ')}, and unknown paths returned 404; root writes returned 405 and \`/v1\` writes 404. Synthetic \`POST\` preflights received no allow-credentials, allow-methods, or allow-headers grant.`),
    bullet('Toolbar overrides were read through the project API as off for production and pre-production, and the project has no Git link.'),
    bullet(`Local validation passed: ${tests}, lint, typecheck, static build, artifact verifier, public-preview smoke test, and loopback-only development smoke test. \`pnpm audit\` reported no vulnerabilities.`),
    '',
  ].join('\n');
}

function parseArgs(argv) {
  const options = { dryRun: false, verifyOnly: false, yes: false, title: 'TODO: title' };
  for (let index = 0; index < argv.length; index += 1) {
    const arg = argv[index];
    if (arg === '--dry-run') options.dryRun = true;
    else if (arg === '--verify-only') options.verifyOnly = true;
    else if (arg === '--yes') options.yes = true;
    else if (arg === '--title' && argv[index + 1]) options.title = argv[(index += 1)];
    else if (arg !== '--') throw new DeployError(`unknown option ${arg}; see the options at the top of scripts/deploy-demo.mjs`);
  }
  if (options.dryRun && options.verifyOnly) throw new DeployError('--dry-run and --verify-only cannot be combined');
  return options;
}

class DeployError extends Error {}
const check = (condition, message) => {
  if (!condition) throw new DeployError(message);
};

/** Runs a command, echoing its output when `echo` is set, and returns stdout + stderr. */
function run(command, args, { cwd = root, echo = false, allowFailure = false } = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd, stdio: ['ignore', 'pipe', 'pipe'] });
    let stdout = '';
    let stderr = '';
    child.stdout.on('data', (chunk) => {
      stdout += chunk;
      if (echo) process.stdout.write(chunk);
    });
    child.stderr.on('data', (chunk) => {
      stderr += chunk;
      if (echo) process.stderr.write(chunk);
    });
    child.on('error', reject);
    child.on('close', (code) => {
      if (code !== 0 && !allowFailure) reject(new DeployError(`${command} ${args.join(' ')} exited with ${code}\n${stderr.trim()}`));
      else resolve({ code, stdout, stderr });
    });
  });
}

function vercel(env) {
  // Outside the repository, so the CLI never writes a .vercel/ link folder here.
  const cwd = tmpdir();
  const scoped = (args) => [...args, '--scope', env.scope, '--no-color'];
  return {
    async version() {
      const { stdout, stderr } = await run(env.bin, ['--version'], { cwd });
      return (`${stdout}\n${stderr}`.match(/\d+\.\d+\.\d+/) ?? ['unknown'])[0];
    },
    async project() {
      const { stdout } = await run(env.bin, scoped(['api', `/v9/projects/${env.project}`]), { cwd });
      return JSON.parse(stdout);
    },
    async deploymentId(host) {
      const { stdout, stderr } = await run(env.bin, scoped(['inspect', host]), { cwd });
      const match = `${stdout}\n${stderr}`.match(/^\s*id\s+(dpl_\w+)/m);
      check(match, `could not read the deployment id for ${host}`);
      return match[1];
    },
    async dryRun() {
      const { stdout } = await run(env.bin, ['deploy', '--cwd', outDir, '--project', env.project, ...scoped(['--dry', '--json'])], { cwd });
      return JSON.parse(stdout);
    },
    deploy() {
      return run(env.bin, ['deploy', '--cwd', outDir, '--project', env.project, ...scoped(['--prod', '--yes'])], { cwd, echo: true });
    },
  };
}

async function localArtifact() {
  const files = await listFiles(outDir);
  const records = [];
  let byteCount = 0;
  for (const path of files) {
    const body = await readFile(join(outDir, path));
    byteCount += body.length;
    if (path !== 'vercel.json') records.push({ path, body, sha256: createHash('sha256').update(body).digest('hex') });
  }
  return { files, records, byteCount, manifest: manifestHash(records) };
}

const request = (url, init = {}) => fetch(url, { redirect: 'manual', ...init });
const bytes = async (response) => Buffer.from(await response.arrayBuffer());

async function verifyOrigin(origin, artifact, iconHref) {
  const index = artifact.records.find((record) => record.path === 'index.html');
  const home = await request(`${origin}/`);
  check(home.status === 200, `${origin}/ returned ${home.status}`);
  const html = await bytes(home);
  check(html.equals(index.body), `${origin}/ does not match out/index.html`);
  check(/<meta name="robots" content="noindex/.test(html.toString('utf8')), `${origin}/ lost noindex`);
  for (const header of SECURITY_HEADERS) check(home.headers.has(header), `${origin}/ is missing ${header}`);
  check(home.headers.get('cache-control') === 'private, no-store, max-age=0', `${origin}/ cache-control is ${home.headers.get('cache-control')}`);
  check(!home.headers.has('set-cookie'), `${origin}/ sets a cookie`);

  const icon = artifact.records.find((record) => record.path === iconHref.slice(1).split('?')[0]);
  check(icon, `out/ has no file for the icon ${iconHref}`);
  check((await bytes(await request(`${origin}${iconHref}`))).equals(icon.body), `${origin}${iconHref} does not match out/`);

  for (const path of [...NOT_FOUND_PATHS, `/missing-${randomUUID()}`]) {
    const status = (await request(`${origin}${path}`)).status;
    check(status === 404, `GET ${origin}${path} returned ${status}, expected 404`);
  }
  const rootWrite = (await request(`${origin}/`, { method: 'POST' })).status;
  check(rootWrite === 405, `POST ${origin}/ returned ${rootWrite}, expected 405`);
  const apiWrite = (await request(`${origin}/v1`, { method: 'POST' })).status;
  check(apiWrite === 404, `POST ${origin}/v1 returned ${apiWrite}, expected 404`);
  for (const path of PREFLIGHT_PATHS) {
    const response = await request(`${origin}${path}`, {
      method: 'OPTIONS',
      headers: { Origin: 'https://example.com', 'Access-Control-Request-Method': 'POST', 'Access-Control-Request-Headers': 'authorization, content-type' },
    });
    const granted = GRANT_HEADERS.filter((header) => response.headers.has(header));
    check(granted.length === 0, `OPTIONS ${origin}${path} granted ${granted.join(', ')}`);
  }
  console.log(`  ${origin}: index and icon match, headers, 404/405 boundaries, and preflights verified`);
}

async function verifyLive(origins, artifact) {
  const index = artifact.records.find((record) => record.path === 'index.html');
  check(index, 'out/index.html is missing; build first');
  const iconHref = index.body.toString('utf8').match(/<link rel="icon" href="([^"]+)"/)?.[1];
  check(iconHref?.startsWith('/'), 'out/index.html has no local icon link');
  for (const origin of origins) await verifyOrigin(origin, artifact, iconHref);

  const mismatched = [];
  for (const { path, body } of artifact.records) {
    if (!(await bytes(await request(`${origins[0]}/${encodeURI(path)}`))).equals(body)) mismatched.push(path);
  }
  check(mismatched.length === 0, `public files differ on ${origins[0]}:\n  ${mismatched.join('\n  ')}`);
  console.log(`  ${origins[0]}: all ${artifact.records.length} public files match byte-for-byte`);
  return iconHref;
}

async function confirm(question) {
  const prompt = createInterface({ input: process.stdin, output: process.stdout });
  try {
    return /^y(es)?$/i.test((await prompt.question(question)).trim());
  } finally {
    prompt.close();
  }
}

async function main() {
  const options = parseArgs(process.argv.slice(2));
  const env = {
    scope: process.env.VERCEL_SCOPE,
    project: process.env.VERCEL_PROJECT ?? 'llm-eval-control-plane-idevelopai',
    bin: process.env.VERCEL_BIN ?? 'vercel',
  };
  check(env.scope, 'set VERCEL_SCOPE to the Vercel workspace slug that owns the project');
  const origins = [SITE_ORIGIN.origin, `https://${env.project}.vercel.app`];
  const cli = vercel(env);
  const cliVersion = await cli.version().catch(() => {
    throw new DeployError(`Vercel CLI not found as "${env.bin}". Install it (npm install --global vercel) or set VERCEL_BIN.`);
  });

  const git = async (...args) => (await run('git', args)).stdout.trim();
  const commit = await git('rev-parse', '--short', 'HEAD');
  const tree = (await git('rev-parse', 'HEAD^{tree}')).slice(0, 8);
  let dashboardTests = null;

  if (!options.verifyOnly) {
    if (!options.dryRun) {
      check((await git('status', '--porcelain')) === '', 'the working tree has uncommitted changes; deploy only committed source');
      await run('git', ['fetch', '--quiet', 'origin', 'main']);
      check((await git('rev-parse', 'HEAD')) === (await git('rev-parse', 'origin/main')), 'HEAD is not origin/main; deploy only reviewed main');
    }
    console.log('\n[1/5] Installing and running the dashboard checks');
    await run('pnpm', ['install', '--frozen-lockfile'], { echo: true });
    const result = await run('pnpm', ['run', 'check'], { echo: true });
    dashboardTests = result.stdout.match(/Tests\s+(\d+) passed/)?.[1] ?? null;
    await run('pnpm', ['audit'], { echo: true });

    console.log('\n[2/5] Inspecting the upload and project settings');
    const artifact = await localArtifact();
    const upload = compareUpload(await cli.dryRun(), artifact.files);
    check(upload.framework === 'Other', `the dry run selected framework ${upload.framework}, expected Other`);
    check(upload.extra.length === 0 && upload.missing.length === 0, `the upload differs from out/: extra ${upload.extra}, missing ${upload.missing}`);
    const project = await cli.project();
    check(project.enablePreviewFeedback === false && project.enableProductionFeedback === false, 'the Vercel toolbar is not off for production and pre-production');
    check(!project.link, 'the project has a Git link; this demo is deployed only from verified local builds');
    const rollbackId = await cli.deploymentId(new URL(origins[0]).host);
    console.log(`  Upload: ${artifact.files.length} files, framework Other${upload.emptyDirectories.length ? `, plus empty ${upload.emptyDirectories.join(', ')}` : ''}`);
    console.log(`  Current production deployment (rollback target): ${rollbackId}`);

    if (options.dryRun) {
      console.log(`\nDry run passed. Manifest SHA-256 ${artifact.manifest}. Nothing was deployed.`);
      return;
    }
    if (!options.yes) {
      check(process.stdin.isTTY, 'confirmation needed; rerun with --yes to deploy without a prompt');
      check(await confirm(`\nDeploy ${commit} to production at ${origins[0]}? [y/N] `), 'cancelled; nothing was deployed');
    }

    console.log('\n[3/5] Deploying to production');
    await cli.deploy();
    const deploymentId = await cli.deploymentId(new URL(origins[0]).host);
    check(deploymentId !== rollbackId, `${origins[0]} still serves ${rollbackId}`);
    for (const origin of origins.slice(1)) check((await cli.deploymentId(new URL(origin).host)) === deploymentId, `${origin} does not serve ${deploymentId}`);

    console.log('\n[4/5] Verifying both origins');
    let iconHref;
    try {
      iconHref = await verifyLive(origins, artifact);
    } catch (error) {
      console.error(`\nLive verification failed. To restore the previous deployment:\n  ${env.bin} rollback ${rollbackId} --scope ${env.scope}`);
      throw error;
    }
    console.log('\n[5/5] Release record for docs/operations/vercel-static-demo.md\n');
    console.log(releaseRecord({
      date: new Date().toISOString().slice(0, 10), title: options.title, origins, commit, tree, deploymentId, rollbackId, cliVersion,
      emptyDirectories: upload.emptyDirectories, fileCount: artifact.files.length, byteCount: artifact.byteCount,
      publicFileCount: artifact.records.length, manifest: artifact.manifest, iconHref, dashboardTests,
    }));
    return;
  }

  console.log('Verifying the live site against the existing out/');
  const artifact = await localArtifact();
  await verifyLive(origins, artifact);
  const deploymentId = await cli.deploymentId(new URL(origins[0]).host);
  console.log(`\nLive deployment ${deploymentId} matches out/: ${artifact.files.length} files / ${artifact.byteCount.toLocaleString('en-US')} bytes, manifest SHA-256 ${artifact.manifest}`);
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  main().catch((error) => {
    console.error(`\ndeploy-demo: ${error instanceof DeployError ? error.message : error.stack}`);
    process.exit(1);
  });
}
