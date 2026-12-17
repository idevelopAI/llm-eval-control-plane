# Static demo deployment

The public demo serves synthetic release evidence from a static export. It does
not connect to the control plane, submit runs, call model providers, retain
browser credentials, or use a hosted database. Local operation is unchanged.

## Build and publish

From `dashboard/`, using the pinned package manager and supported Node version:

```bash
pnpm install --frozen-lockfile
pnpm run check
```

The check runs the default `pnpm run build`, generating a native Next.js static
export in `out/` plus its reviewed `vercel.json`, followed by static-preview and
local-development smoke tests. `build:vercel` is an alias for the same build.
The artifact verifier requires static routes, no proxy rewrites or server
actions, only the public fixture client entry, and the exact CDN policy.
It rejects symlinks, unexpected file types, source maps,
credential markers, local write controls, provider endpoints, stale metadata,
and gradients. Application chunks must contain no data requests or browser
persistence. Generated artifacts remain ignored by Git.

Upload **only the contents of `dashboard/out/`** to the existing Hobby project
`llm-eval-control-plane-idevelopai`. With the authenticated Vercel CLI, run from
`dashboard/`, replacing `YOUR_EXISTING_HOBBY_WORKSPACE` with the project's actual
workspace slug:

```bash
# Inspect the upload boundary without creating a deployment.
vercel deploy --cwd out --project llm-eval-control-plane-idevelopai \
  --scope YOUR_EXISTING_HOBBY_WORKSPACE --dry --json

# Publish only after reviewing the dry run and passing the checks above.
vercel deploy --cwd out --project llm-eval-control-plane-idevelopai \
  --scope YOUR_EXISTING_HOBBY_WORKSPACE --prod
```

The dry run must identify the `Other` framework and list only the verified static
export and `vercel.json`. CLI authentication stays outside the artifact. Do not
upload the repository root, `.next/`, `.env` files, backend source, or local
evidence. Do not select a framework, build command, Pro trial, runtime secret,
integration, or paid add-on. Do not use `--prebuilt`: a Next.js `out/` directory
is a static export, not Vercel's separate Build Output API format.

In Project Settings → General → Vercel Toolbar, set both production and
pre-production overrides to **Off**. Apply this before deployment when possible;
otherwise redeploy the same source with the updated settings. This avoids
Vercel appending a toolbar loader to an otherwise byte-identical static asset.
Leave Web Analytics and Speed Insights disabled.

The [new-project Drop flow](https://vercel.com/drop) creates a project; it does
not set up automatic Git deployments. Do not repeat that flow for updates. An
alternative upload must be explicitly scoped to the existing project, with
`index.html` and `vercel.json` at its root, preserving the static-only boundary.
The deployment's **Redeploy** action reuses the same source with current project
settings; it does not upload changed local files.

## Scripted deploy and verification

`pnpm run deploy:demo` runs the steps above and the live checks in
[Verification and rollback](#verification-and-rollback) as one command. Run it
from `dashboard/` with the Vercel CLI signed in:

```bash
# Check, build, and inspect the upload without deploying.
VERCEL_SCOPE=YOUR_EXISTING_HOBBY_WORKSPACE pnpm run deploy:demo --dry-run

# Deploy reviewed main and verify it. Asks before publishing.
VERCEL_SCOPE=YOUR_EXISTING_HOBBY_WORKSPACE pnpm run deploy:demo --title "Short title"

# Re-verify the live site against the out/ that was just deployed.
VERCEL_SCOPE=YOUR_EXISTING_HOBBY_WORKSPACE pnpm run deploy:demo --verify-only
```

A production deploy refuses uncommitted changes and any commit other than
`origin/main`. It then runs the frozen install, `pnpm run check`, and
`pnpm audit`, and compares the dry-run upload with `out/` (the empty
`_next/<build-id>/` directory that Next.js leaves is allowed). It confirms the
toolbar overrides are off and the project has no Git link, and records the
current production deployment as the rollback target. It deploys only after
you confirm, or with `--yes`. After the deploy, it checks that both origins
serve the new deployment and repeats every live check above, including a
byte-for-byte comparison of all public files. If a live check fails, it prints
the `vercel rollback` command for the recorded target. On success it prints the
release-record entry, with the manifest hash, for this file's
[Release record](#release-record); fill in its title and source description.

Each build has a new Next.js build ID, so `--verify-only` compares the live
site only with the `out/` directory that was deployed, not with a later build.
`VERCEL_PROJECT` and `VERCEL_BIN` override the project name and CLI path.

## Cost and access boundary

Use [Vercel Hobby](https://vercel.com/docs/plans/hobby) only for eligible personal,
non-commercial use. Static hosting still consumes Vercel request and transfer
allowances; it is not unlimited. Reaching free-plan limits can make the demo
unavailable until the limit resets. This configuration provisions no billable
add-on and does not upgrade the account. It requires no custom domain purchase.

Visitors download static files and interact with preloaded synthetic evidence.
There is no ChatGPT, Codex, model-provider, or control-plane request in that
interaction path. Development and deployment tooling are separate from visits.

## Verification and rollback

Before changing the public README link, verify the assigned production URL:

- It is reachable without cookies or a sign-in challenge.
- Canonical and social metadata use the assigned Vercel origin, and `noindex`
  remains enabled.
- The existing CSP, referrer, frame, MIME, permissions, and cross-origin headers
  are present. Root HTML remains `private, no-store, max-age=0`.
- `/api` and `/v1` paths return 404 for reads and writes; other writes are denied.
  Unknown paths return 404, not a successful dashboard fallback.
- Check `OPTIONS` separately: Vercel can synthesize an empty 204 for static
  responses despite the configured 404/405. It must not expose a backend, return
  application data, or grant cross-origin preflight permission. An empty 204 is
  not evidence of an available API.
- Vercel may add `Access-Control-Allow-Origin: *` to public static HTML and
  static error responses. Verify that those bodies still match the public
  export, that preflight responses do not grant permission, and that no response
  sets `Access-Control-Allow-Credentials`, `Access-Control-Allow-Methods`, or
  `Access-Control-Allow-Headers`. Do not confuse this CDN behavior with the
  local preview, which emits no CORS allowance.
- Assets load, gate selection and filters work, and no local credential controls
  appear. The deployment has static assets only, with no server functions.
- At phone, tablet, and laptop widths, check that every gate's scores, delta,
  coverage, and outcome remain inside its card. The compact layout follows the
  ledger's available width, not just the viewport width.
- Compare every public file with the local verified export, including JavaScript;
  a host-injected toolbar must not silently bypass the artifact checks.

If a candidate fails these checks, retain the last verified Vercel deployment
and repair the artifact. Roll back an unsafe deployment to the preceding verified
Vercel version, or withdraw public access if no safe version is available, then
repeat artifact and live-origin verification. The old host is not a public
fallback, and its retired build path is no longer maintained. See
[ADR 0015](../adr/0015-native-static-vercel-hosting.md).

## Release record

### Current release — 2026-12-17 (Next.js 16.5 and security floors)

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: `main` at `87d4735` (tree `995e289c`), which moves the
  dashboard to Next.js 16.5.0 and Vite 8.4.2, adds the December security
  floors, and stops builds writing `AGENTS.md`. The page content and design
  are unchanged.
- Deployment: `dpl_8PuQNQivW1d3FcTr4rmyjmVz5hpF`, Ready / Production.
  Published with Vercel CLI 65.8.0 after an upload dry run that listed only the
  static export, `vercel.json`, and the empty `_next/<build-id>/` directory under
  the `Other` framework. The preceding verified deployment,
  `dpl_4mJXzyp7npFJY5ML6YzzKULecggL`, remains the rollback target.
- Artifact: 61 regular files / 1,559,735 bytes, including `vercel.json`.
- All 60 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `64c7d4994ef2d2e9b142f2357c6affcd9879dac27ebba27136ad1da5ecfbbad8`.
- On both origins: root HTML matched the export and links `/favicon.svg?v=2`,
  which returns the gate-bar icon; `noindex`, `private, no-store, max-age=0`, and
  all five security headers were present and no cookie was set. Reads of `/api`,
  `/v1`, `/v1/probe`, `/.env`, `/package.json`, `/vercel.json`, `/AGENTS.md`,
  and unknown paths returned 404; root writes returned 405 and `/v1` writes 404.
  Synthetic `POST` preflights received no allow-credentials, allow-methods, or
  allow-headers grant. The page rendered with no console errors.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link.
- Local validation passed: 298 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. `pnpm audit` reported no vulnerabilities with no ignored
  advisories.

### Previous release — 2026-11-18 (dependency updates)

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: `main` at `5914bd6` (tree `40800591`), which moves the
  dashboard to Next.js 16.4.6, Vite 8.3.8, and the current test dependencies.
  The page content and design are unchanged.
- Deployment: `dpl_4mJXzyp7npFJY5ML6YzzKULecggL`, Ready / Production.
  Published with Vercel CLI 65.8.0 after an upload dry run that listed only the
  static export and `vercel.json` under the `Other` framework. The dry run also
  listed the empty `_next/<build-id>/` directory that Next.js 16.4.6 leaves in
  the export; it holds no files. The preceding verified deployment,
  `dpl_9dGtA64pghf2fUnz7Qi7qbZ65AyR`, remains the rollback target.
- Artifact: 59 regular files / 1,545,648 bytes, including `vercel.json`.
- All 58 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `1ac897fe4cb6697a6938bc331f1c9e6aa17bbce2fc831bb8f8d095a09e75b019`.
- On both origins: root HTML matched the export and links `/favicon.svg?v=2`,
  which returns the gate-bar icon; `noindex`, `private, no-store, max-age=0`, and
  all five security headers were present and no cookie was set. Reads of `/api`,
  `/v1`, `/v1/probe`, `/.env`, `/package.json`, `/vercel.json`, and unknown
  paths returned 404; root writes returned 405 and `/v1` writes 404. Synthetic
  `POST` preflights received no allow-credentials, allow-methods, or
  allow-headers grant.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link.
- Local validation passed: 298 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. `pnpm audit` reported no vulnerabilities.

### Earlier release — 2026-11-15 (versioned favicon URL)

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: `main` at `d78527f` (tree `b51da797`), which links the icon as
  `/favicon.svg?v=2` so browsers that cached the previous tab icon fetch the
  new one. The build was prepared from the #140 branch, which merged with the
  same tree before the upload.
- Deployment: `dpl_9dGtA64pghf2fUnz7Qi7qbZ65AyR`, Ready / Production.
  Published with Vercel CLI 65.8.0 after an upload dry run that listed only the
  static export and `vercel.json` under the `Other` framework. The preceding
  verified deployment, `dpl_CaJZSycbUyArHiK2QNXJWwNsB78E`, remains the rollback
  target.
- Artifact: 59 regular files / 1,545,675 bytes, including `vercel.json`.
- All 58 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `f22f8b38d71c11b801a39a927de369cdea131af82392c93e2a784efa2e74f229`.
- On both origins: root HTML matched the export and links `/favicon.svg?v=2`,
  which returns the gate-bar icon; `noindex`, `private, no-store, max-age=0`, and
  all five security headers were present and no cookie was set. Reads of `/api`,
  `/v1`, `/v1/probe`, `/.env`, `/package.json`, `/vercel.json`, and unknown
  paths returned 404; root writes returned 405 and `/v1` writes 404. Synthetic
  `POST` preflights received no allow-credentials, allow-methods, or
  allow-headers grant.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link.
- Local validation passed: 298 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. `pnpm audit` reported no vulnerabilities.

### Earlier release — 2026-11-15 (favicon)

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: the #138 branch at `4ff6377`, deployed while its last
  backend-only check finished; it then merged as `main` at `0a9e652` with an
  identical tree (`632a68d1`). The release replaces the favicon with the
  gate-bar mark.
- Deployment: `dpl_CaJZSycbUyArHiK2QNXJWwNsB78E`, Ready / Production.
  Published with Vercel CLI 65.8.0 after an upload dry run that listed only the
  static export and `vercel.json` under the `Other` framework. The preceding
  verified deployment, `dpl_AwP8sNnSsbBbrynh35qaXVdsd7vB`, remains the rollback
  target.
- Artifact: 59 regular files / 1,545,627 bytes, including `vercel.json`.
- All 58 public files matched the local export byte-for-byte on the short
  origin, including `favicon.svg` served as `image/svg+xml`. Public-file
  manifest SHA-256:
  `29ae1de59fbbb8f6235c3ba4972665f78d8316fa1ccd257c726e2ef85d596f26`.
- On both origins: root HTML matched the export and links `/favicon.svg`, with
  `noindex` and `private, no-store, max-age=0`; all five security headers were
  present and no cookie was set. Reads of `/api`, `/v1`, `/v1/probe`, `/.env`,
  `/package.json`, `/vercel.json`, and unknown paths returned 404; root writes
  returned 405 and `/v1` writes 404. Synthetic `POST` preflights received no
  allow-credentials, allow-methods, or allow-headers grant.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link.
- Local validation passed: 298 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. `pnpm audit` reported no vulnerabilities.

### Earlier release — 2026-11-15 (empty-lens fix)

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: `main` at `ea8fef4` (an empty slice lens labels the
  selected gate as outside the lens and offers Show all gates).
- Deployment: `dpl_AwP8sNnSsbBbrynh35qaXVdsd7vB`, Ready / Production.
  Published with Vercel CLI 65.8.0 after an upload dry run that listed only the
  static export and `vercel.json` under the `Other` framework. The preceding
  verified deployment, `dpl_DwkBRvc9yZ9Tb49bhyjVHbupcNk3`, remains the rollback
  target.
- Artifact: 59 regular files / 1,545,944 bytes, including `vercel.json`, built
  from the tree `main` holds.
- All 58 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `442183eeaf12abb0b91e812f290975cbff5cd83c8df3b8c8f7a5e4c77124951a`.
- On both origins: root HTML matched the export with `noindex` and
  `private, no-store, max-age=0`; all five security headers were present and no
  cookie was set. Reads of `/api`, `/v1`, `/v1/probe`, `/.env`, `/package.json`,
  `/vercel.json`, and unknown paths returned 404; root writes returned 405 and
  `/v1` writes 404. Synthetic `POST` preflights received no allow-credentials,
  allow-methods, or allow-headers grant.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link. In the browser, the
  Answerability lens showed the outside-lens note and Show all gates restored
  all four gates, with no credential inputs.
- Local validation passed: 297 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. `pnpm audit` reported no vulnerabilities.

### Earlier release — 2026-11-15 (pinned header)

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: `main` at `8d55114` (pinned header, live-mode header order,
  and a fixture that mirrors the README quickstart's output).
- Deployment: `dpl_DwkBRvc9yZ9Tb49bhyjVHbupcNk3`, Ready / Production.
  Published with Vercel CLI 65.8.0 to the existing Hobby project after an upload
  dry run that listed only the static export and `vercel.json` under the
  `Other` framework. The preceding verified deployment,
  `dpl_4jWFUc7rX7hXyvpUk4j4MnZKMLDZ`, remains the rollback target.
- Artifact: 59 regular files / 1,545,363 bytes, including `vercel.json`, built
  from the same tree that `main` holds after the merge.
- All 58 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `2513b1696c29c1125a330c719f3e81e5f14aaabc2a1aefe5ff4a576e83f9d394`.
- On both origins: root HTML matched the export, carried the quickstart's
  decision digest, kept `noindex` and `private, no-store, max-age=0`, and set no
  cookie; all five security headers were present. Reads of `/api`, `/v1`,
  `/v1/probe`, `/.env`, `/package.json`, `/vercel.json`, and unknown paths
  returned 404; root writes returned 405 and `/v1` writes 404. Synthetic `POST`
  preflights received no allow-credentials, allow-methods, or allow-headers
  grant.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link. In the browser, slice
  filters, failed-gate review, and section navigation with the pinned header
  worked, with no credential inputs.
- Local validation passed: 296 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. `pnpm audit` reported no vulnerabilities.

### Earlier release — 2026-11-09

- Production URL: <https://evalcontrol.vercel.app/>; the original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> serves the same
  deployment.
- Dashboard source: `main` at `92089f8` (gate score bars and the recaptured
  social preview image).
- Deployment: `dpl_4jWFUc7rX7hXyvpUk4j4MnZKMLDZ`, Ready / Production.
  Published with Vercel CLI 65.8.0 to the existing Hobby project after an upload
  dry run that listed only the static export and `vercel.json` under the
  `Other` framework. The preceding verified deployment,
  `dpl_Em2xGGNHxr1tXCZUTPYSqJrg1WXt`, remains the rollback target.
- Artifact: 59 regular files / 1,546,295 bytes, including `vercel.json`. The
  export is smaller than the previous release because the new `og.png` is.
- All 58 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `69a7ecb51c1e3add0843eb8bcbe664296c3ef7a59ece313bebba164367fe5737`.
- On both origins: root HTML matched the export with `noindex` and
  `private, no-store, max-age=0`; the expected security headers were present and
  no cookie was set. Reads of `/api`, `/v1`, `/v1/probe`, `/.env`,
  `/package.json`, `/vercel.json`, and unknown paths returned 404; root writes
  returned 405 and `/v1` writes 404. `OPTIONS` returned empty 204s on `/`,
  `/index.html`, `/v1`, and `/v1/probe` and 404 on `/api`, with no
  allow-credentials, allow-methods, or allow-headers grant.
- Toolbar overrides were read through the project API as off for production and
  pre-production, and the project has no Git link. No toolbar loader appeared on
  the live page. Slice filters, failed-gate review, and the score bars worked in
  the browser, with no credential inputs.
- Local validation passed: 295 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. The dependency audit reported no high or critical findings; one
  moderate `minimatch` advisory (GHSA-g3hv-75wg-m249) remains in the lint
  toolchain, outside the export.

### Earlier release — 2026-10-30

- Production URL: <https://evalcontrol.vercel.app/>, added to the existing
  project as a second `vercel.app` domain. The original
  <https://llm-eval-control-plane-idevelopai.vercel.app/> still serves the same
  deployment; canonical and social metadata now use the short origin.
- Dashboard source: `main` at `bd49ed9` (dark console redesign and batched
  dependency updates) plus the site-origin change recorded with this release.
- Deployment: `dpl_Em2xGGNHxr1tXCZUTPYSqJrg1WXt`, Ready / Production.
  Published with Vercel CLI 65.8.0 to the existing Hobby project after an upload
  dry run that listed only the static export and `vercel.json` under the
  `Other` framework. The preceding verified deployment,
  `dpl_C9uF75ButNjLpm7d2baCDQSbUYKK`, remains the rollback target.
- Artifact: 59 regular files / 2,380,775 bytes, including `vercel.json`; the dry
  run also counts the empty `_next/<build-id>/` directory.
- All 58 public files matched the local export byte-for-byte on the short
  origin. Public-file manifest SHA-256:
  `570001dca90f41310ff06b27dc6c2cc9294e002980e2fee37847073badea65fa`.
- On both origins: root HTML matched the export with `noindex` and
  `private, no-store, max-age=0`; the expected security headers were present and
  no cookie was set. Reads of `/api`, `/v1`, `/v1/probe`, `/.env`,
  `/package.json`, `/vercel.json`, and unknown paths returned 404; root writes
  returned 405 and `/v1` writes 404.
- `OPTIONS` again returned empty 204s on `/`, `/index.html`, `/v1`, and
  `/v1/probe` and 404 on `/api`. Synthetic `POST` preflights with authorization
  and content-type headers received no allow-credentials, allow-methods, or
  allow-headers grant.
- Toolbar overrides were confirmed Off for production and pre-production before
  publishing; no toolbar loader appeared on the live page. Slice filters,
  failed-gate review, and the fixture-only data source worked in the browser,
  with no credential inputs.
- Local validation passed: 294 dashboard tests, lint, typecheck, static build,
  artifact verifier, public-preview smoke test, and loopback-only development
  smoke test. No account upgrade, paid add-on, Git integration, backend, or
  runtime credential was introduced.

### Earlier release — 2026-09-29

- Production URL: <https://llm-eval-control-plane-idevelopai.vercel.app/>.
- Dashboard source revision: `5fbfc0b02856a12f87dc4fe960f9ecb561ac6ab0`.
  Subsequent README and release-record changes do not alter the export.
- Deployment: `dpl_C9uF75ButNjLpm7d2baCDQSbUYKK`, Ready / Production.
  Published with Vercel CLI 60.1.3 to the existing Hobby project, uploading only
  the reviewed static export after an upload dry run.
- Artifact: 59 regular files / 2,384,965 bytes, including `vercel.json`.
  Vercel serves 58 static assets; no server functions are deployed.
- All 58 public files matched the local export byte-for-byte, including CSS,
  JavaScript, HTML, and images. Public-file manifest SHA-256:
  `3f76b6ac19faf3b34a979b9f86a721e6cd1d2fc92307c361da6a6df95f2aa6a1`.
  This hashes sorted records of `path`, a NUL separator, the file's SHA-256,
  and a newline; the host-only `vercel.json` is excluded.
- 53 unauthenticated method/path checks passed. `/api`, `/api/probe`, `/v1`,
  and `/v1/probe` denied reads and writes with 404; root/index writes returned
  405. Unknown reads and `/.env`, `/.git/config`, `/package.json`, and
  `/vercel.json` returned 404. Security headers, canonical/social metadata,
  `noindex`, and private/no-store HTML caching matched the expected policy.
- The four empty-204 `OPTIONS` exceptions remained `/`, `/index.html`, `/v1`,
  and `/v1/probe`. Synthetic preflights requested `POST` with authorization and
  content-type headers; no response granted preflight permission. Some public
  HTML and error responses carried the CDN's wildcard origin header, but their
  bodies matched the public export. No credential allowance, allowed-method or
  allowed-header grant, or cookie was present.
- Gate filters, the empty state, failed-gate navigation, score expansion, and
  bounded distributions worked in the browser. A laptop-width overflow found
  during verification was fixed by sizing the compact gate layout against its
  panel. All four gate rows fit at 320, 390, 768, 1024, 1280, 1440, and 1920px
  viewport widths in the local production export; the corrected layout was
  also visually verified on the public deployment.
- Local validation passed: 294 tests across 23 files, 6 static-boundary tests,
  generated API types, lint, typecheck, native static build, artifact verifier,
  public-preview smoke test, and loopback-only development smoke test.
  The locked dependency audit reported no known vulnerabilities.
- No account upgrade, paid add-on, backend, database, runtime credential, or
  model-provider integration was introduced. Toolbar injection remains off;
  Web Analytics and Speed Insights remain disabled. Static delivery and
  deployment still consume the existing Hobby allowances.

### Earlier release — 2026-09-25

Verified on **2026-09-25**:

- Production URL: <https://llm-eval-control-plane-idevelopai.vercel.app/>.
- Source revision: `8e5b118` (the release-record update is documentation only).
- Final deployment: `dpl_8GfuW1wNs9LmEkWPy2561GbaceHm`, Ready / Production.
- Uploaded ZIP SHA-256:
  `c31eb1460f779b5dac64826fb651510acf31e3d0103e28a4e810cc57e7f90c54`.
- Artifact: 59 files / 2,385,050 bytes, including the host configuration.
  Vercel reports 58 static assets and no deployed functions.
- All 58 public files matched the local export byte-for-byte after disabling
  the toolbar and redeploying. Canonical/social metadata and `noindex` matched.
- 49 unauthenticated method/path checks passed with the expected security
  headers. Reads and writes to `/api`, `/api/probe`, `/v1`, and `/v1/probe`
  returned 404. Root/index writes returned 405; unknown reads returned 404.
  The observed `OPTIONS` exceptions were empty 204 responses on `/`,
  `/index.html`, `/v1`, and `/v1/probe`, without an
  `Access-Control-Allow-Origin` header.
- Root HTML retained `private, no-store, max-age=0` and set no cookie.
  Language/task filters, the answerability empty state, failed-gate navigation,
  case expansion, and bounded distribution updates were verified in-browser.
- Hobby workspace retained; no paid add-ons, model-provider credentials,
  database, Git integration, Web Analytics, or Speed Insights were configured.
- Local checks passed: 473 dashboard tests, 6 static-boundary tests, lint,
  typecheck, both production builds and their verifiers, and the existing public
  response smoke test. A full-history redacted secret scan found no leaks.

### Former host access withdrawal

On **2026-09-25**, after the Vercel checks above, the former Site was changed to
owner-only access with explicit approval. It had no additional allowed users or
groups, and an anonymous request returned 401. It remains privately recoverable;
it was not deleted. The [former release record](public-site-release.md) describes
historical evidence only and is not an active deployment or rollback guide.

### Source cleanup

The current source uses only native Next.js development and static export.
Legacy hosting metadata, plugin dependencies, Worker build configuration, and
the unused platform-authenticated read prototype have been removed. The
September 29 release deploys this cleaned source and the subsequent dependency
and responsive-layout updates. The September 25 record is retained as historical
evidence, not the current artifact. Neither the cleanup nor the new Vercel
deployment changes the former host's owner-only access setting.
