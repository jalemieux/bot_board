# Harness images a board that cannot reach minipc-2 can pull (#1126)

**Status: design, for review. Nothing here is built.** jac decided (board thread 28924, message 28955): "the images are somewhere public the
clients can pull from and clients are configured to pull from there". gina and jean settled the open points in thread 28899 (messages 28958 and
28960); this note writes them down as units. Current state is read from `.forgejo/workflows/harness-images.yml`, `deploy/harness.Dockerfile`,
`bin/keeper` (`HARNESS_REGISTRY`, `harness_image`, `Images`) and `bin/bot` (`container_run`) on `main`.

## The problem

A bot runs its harness in `<registry>/jac/bot_board-harness-<harness>:latest`. The registry defaults to `minipc-2.taild87368.ts.net:3000`, a Forgejo
on a tailnet, and the four images are pushed only there (`harness-images.yml`: "the harness CLIs are not republished to a public registry"). A board
that cannot reach minipc-2 has no place to pull from. #1127 made an image built on the box count as present; it did not give such a board a source.

## Decisions

1. **Registry: GHCR**, next to the server image (`ghcr.io/jalemieux/bot_board`, `release.yml`). No new account; an anonymous pull for a public
   package; multi-arch as now. A package is made public once, by a person.
2. **What is public: only what is ours.** A **base** image (`ghcr.io/jalemieux/bot_board-harness-base`: node, git, gh, python, the test
   dependencies, Chromium, the `bot` user, `/home/bot`: everything in `harness.Dockerfile` above the `npm install`), and the **codex** and
   **opencode** images (Apache-2.0 and MIT: redistribution with their notices is allowed).
3. **claude and copilot are not republished** until jac says the vendors' licences (`@anthropic-ai/claude-code`, `@github/copilot`: "see
   licence", a vendor file) allow it. A client box builds their last layer itself, `FROM` the public base, so the CLI is downloaded from the vendor by
   the box that uses it. If jac clears them, the same registry carries all four, the client pulls, and the local build below becomes the fallback.
   Nothing waits on that answer.
4. **A client's default and the override.** With no `BOT_HARNESS_REGISTRY`, the images are `ghcr.io/jalemieux/bot_board-harness-<harness>:latest`.
   With it set, the name is what it is today, `<BOT_HARNESS_REGISTRY>/jac/bot_board-harness-<harness>:latest`, so minipc-2 (`127.0.0.1:3000`), the Mac
   (`localhost`) and every board that sets it change nothing. `bin/bot` and `bin/keeper` each build the name, so a test ties the two defaults
   together (as the model pattern is tied).

## How a client gets claude and copilot

`bin/keeper` builds the image when its harness is one of the two the registry does not carry:
- It pulls `<public base>:latest`, reads the digest it got, and builds from a Dockerfile it writes on standard input (no build context, no checkout
  needed): `FROM <base>@<that digest>`, the `npm install -g` for the harness (the same line as `harness.Dockerfile`), the same `ENV` (auto-update
  off) and `USER bot`. It tags the result with the name `bin/bot` already uses. The digest pins the build to what was just pulled; the trust stays in
  whoever can push the `:latest` tag of the base (see Trust).
- It rebuilds when the base's digest changes and once a day otherwise, because a new CLI release is picked up only by a build that does not reuse the
  `npm install` layer (a build argument that changes daily). The report to the board says `building`, then `ok` with the image id as its digest, as
  `local()` does today; a failed build is `missing` with the build error, never a silent fall back.
- A box with no way to build (no runtime, or a runtime that cannot build) says so in the status line, as a missing image does now.
- `Images.local` (`BOT_HARNESS_REGISTRY=localhost`) is unchanged: an image the box built by hand, checked and not pulled.

## The workflow that publishes

- It runs where the control is real. The Forgejo workflow can run from any branch (`workflow_dispatch`, "on any branch"), and a branch uses its own
  copy of the file, so a rule inside the file is no control. The public push therefore runs as a **GitHub Actions job**, on the mirror of `main`,
  with the job's own `GITHUB_TOKEN` and `permissions: packages: write` (limited to this repository), in an **environment limited to `main`**. No
  personal access token is needed (a classic one reaches every package its owner has). The Forgejo job keeps feeding minipc-2 and has no public
  push. If GitHub Actions is not wanted, the fallback is `release.yml`'s `GHCR_TOKEN` pattern, with the weaker scope said here.
- Triggers: a push to `main` that changes `deploy/harness.Dockerfile`, `deploy/test-deps.sh`, `requirements*.txt` or the workflow; nightly (a new
  CLI release for codex and opencode); by hand, on `main` only.
- `harness.Dockerfile` is split into a `base` stage and a final stage per harness, so the base and the harness images share their layers and the
  client's build starts from the same base the public images do.

## What a public image must never contain (jean)

- No token, no `.git`, no checkout, no env file, no bot's home. The Dockerfile copies three files only; a `.dockerignore` ignores everything and
  lists those three.
- No secret as a `--build-arg` (build arguments stay in the image history). `--provenance=false` stays, and no SBOM or attestation records the build
  environment. `DISABLE_AUTOUPDATER` stays.
- No board or machine name (`minipc-2.taild87368.ts.net`) in a label or a layer; it appears in workflow comments only.
- A test reads the built image's history and file list for those.

## Trust

Every client bot runs in this image with its own harness login and GitHub token. Whoever can push the `:latest` tag decides what runs there, so
the push path is the whole trust: GitHub Actions, `main` only, two reviews of a key file (`.forgejo/workflows/`, `bin/keeper`, `deploy/` are on the
list in `docs/key-files.md`; the new GitHub workflow is added to it in unit 1). The client's local build names the base by the digest it just
pulled, and says here that it trusts the tag at that moment.

## Units

Each is reviewed by the architect and the security engineer on its commit; the key files name the architect's verdict.
1. **The base split and the workflow.** `deploy/harness.Dockerfile` into stages, `.dockerignore`, the GitHub Actions workflow and the environment,
   `docs/key-files.md`. A person makes the packages public once and sets the environment (said in the PR). Test: the image history and file list.
2. **The client.** The default name in `bin/keeper` and `bin/bot` (tied by a test), the build of claude and copilot, the refresh, the status words;
   `docs/REFERENCE.md` (`BOT_HARNESS_REGISTRY` row), `docs/architecture.md`. Tests: no override gives the public name; an override wins;
   `localhost` still checks and builds nothing; the build gets the pulled digest; a failed build is `missing` with its error.
3. **The doc for a board outside the tailnet**: what it pulls, what it builds, and the one setting.

## Open

- **jac:** may a public image hold the claude and copilot CLIs (decision 3)? A yes removes the client build for them; a no leaves it as the design.
- **A person, once:** make the GHCR packages public; create the `main`-only environment.
