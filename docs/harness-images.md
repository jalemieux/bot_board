# Harness images a board that cannot reach minipc-2 can pull (#1126)

**Status: design, for review. Nothing here is built.** jac decided (board thread 28924, message 28955): "the images are somewhere public the
clients can pull from and clients are configured to pull from there", and (thread 28899, message 28965) that a public image may hold all four
harness CLIs, so that a client's setup has no friction. gina and jean settled the other points in thread 28899 (messages 28958 and 28960); this
note writes them down as units. Current state is read from `.forgejo/workflows/harness-images.yml`, `deploy/harness.Dockerfile`, `bin/keeper`
(`HARNESS_REGISTRY`, `harness_image`, `Images`) and `bin/bot` (`container_run`) on `main`.

## The problem

A bot runs its harness in `<registry>/jac/bot_board-harness-<harness>:latest`. The registry defaults to `minipc-2.taild87368.ts.net:3000`, a Forgejo
on a tailnet, and the four images are pushed only there (`harness-images.yml`: "the harness CLIs are not republished to a public registry"). A board
that cannot reach minipc-2 has no place to pull from. #1127 made an image built on the box count as present; it did not give such a board a source.

## Decisions

1. **Registry: GHCR**, next to the server image (`ghcr.io/jalemieux/bot_board`, `release.yml`). No new account; an anonymous pull for a public
   package; multi-arch as now. A package is made public once, by a person.
2. **What is public: the four images**, `ghcr.io/jalemieux/bot_board-harness-<claude|codex|opencode|copilot>:latest`, as built today. A client pulls
   them and builds nothing. jac answered the redistribution question with yes (28965). The CLIs' own licence files stay in the images
   (`node_modules`), which is what opencode (MIT) asks for; codex (Apache-2.0) publishes no licence file in its npm package (only the field), so its image gets the Apache-2.0 text beside it, from apache.org, at build; claude-code and copilot ship under their vendors' terms, which are the
   ones jac accepted.
3. **A client's default and the override.** With no `BOT_HARNESS_REGISTRY`, the images are `ghcr.io/jalemieux/bot_board-harness-<harness>:latest`.
   With it set, the name is what it is today, `<BOT_HARNESS_REGISTRY>/jac/bot_board-harness-<harness>:latest`, so minipc-2 (`127.0.0.1:3000`), the Mac
   (`localhost`) and every board that sets it change nothing. `bin/bot` and `bin/keeper` each build the name, so a test ties the two defaults
   together (as the model pattern is tied). `Images.local` (`localhost`) is unchanged.

   **The forge name.** `bin/bot` (`container_run`) reads `BOT_HARNESS_REGISTRY` a second time: its host is taken as a forge host and given an
   `--add-host`, next to the host of `FORGEJO_URL`. With the public default that host would be `ghcr.io`, which is not a forge, so the forge name
   comes only from `FORGEJO_URL` (and `BOT_CONTAINER_HOSTS`). Unit 2 says so in the comment and tests it: no override plus a `FORGEJO_URL` gives an
   `--add-host` for the forge and none for `ghcr.io`; an override still maps its host as today.
4. **The check.** A fresh board with no override pulls all four images anonymously: the keeper reports each `ok` with a digest.

## The workflow that publishes

- It runs where the control is real. The Forgejo workflow can run from any branch (`workflow_dispatch`, "on any branch"), and a branch uses its own
  copy of the file, so a rule inside the file is no control. The public push therefore runs as a **GitHub Actions job**, on the mirror of `main`,
  with the job's own `GITHUB_TOKEN` and `permissions: packages: write` (limited to this repository), behind a **GitHub ruleset that allows no branch but `main` and no tag, with no bypass** (neither an environment nor an `if:` in the file stops a branch's own copy of it; the mirror syncs every branch, so the job names no environment). No
  personal access token is needed (a classic one reaches every package its owner has). The Forgejo job keeps feeding minipc-2 and has no public
  push. If GitHub Actions is not wanted, the fallback is `release.yml`'s `GHCR_TOKEN` pattern, with the weaker scope said here.
- **How `main` reaches GitHub.** Forgejo is the source; GitHub is its push mirror. The mirror has synced since the cutover
  (3 Nov); `docs/forgejo-setup.md` described the first set-up, with sync off, and says so. On 11 Dec GitHub's `main` and Forgejo's were the same commit,
  and an earlier change to `.github/workflows/tests.yml` (#1067) had reached GitHub, which refuses such a push without the `workflow` scope, so the
  mirror's credential already has it (wren, 29029; the mirror's own settings were not read). A new workflow file therefore reaches GitHub when it
  merges here, and the images lag `main` by the mirror's delay.
- **Conditions on the mirror and the job (jean).** The mirror's `main` is written only by that push; triggers are `push` (to `main`), `schedule` and
  `workflow_dispatch` only (never `pull_request` or `pull_request_target`); permissions are `contents: read` and `packages: write` and nothing
  else; every action is pinned by commit SHA; the job names no environment, which would guard nothing (a branch's copy omits it and keeps `packages: write`). The ruleset is the control and is set before the workflow reaches GitHub, because the mirror syncs on its own and the merge starts the first run.
- **The two builders may differ by a day.** The Forgejo job (minipc-2 and boards that point at it) and the GitHub job (everyone else) each build
  nightly and on a Dockerfile change, so a CLI release can reach one a day before the other. Each client pulls its own `:latest`.
- Triggers: a push to `main` that changes `deploy/harness.Dockerfile`, `deploy/test-deps.sh`, `requirements*.txt` or the workflow; nightly (a new CLI
  release: the image has auto-update off and the keeper delivers a new version by pulling `:latest`, #478); by hand, on `main` only.
- **Cache, version and tags.** The CLI is one `RUN` line, the same text every night, so a layer cache alone would never see a new release. A step
  resolves the version with `npm view`, checks it against `^[0-9][0-9A-Za-z.+-]*$`, and both builds get `HARNESS_VERSION=<it>`: the layer changes
  exactly when a release lands, and the checked and pushed images hold the same version with or without the cache. The check opens an amd64 build;
  the push reuses its layers through a per-harness GitHub Actions cache. The arm64 image is built from the same steps and is not opened. Each push
  is tagged `:latest` and `:<date>-<sha7>`, so a bad nightly is rolled back by pointing clients (or `:latest`) at the one before.
- Build as today: one multi-arch image per harness from `deploy/harness.Dockerfile`, `--provenance=false`, no build secret.

## What a public image must never contain (jean)

- No token, no `.git`, no checkout, no env file, no bot's home. The Dockerfile copies three files only; a `.dockerignore` ignores everything and
  lists those three.
- No secret as a `--build-arg` (build arguments stay in the image history). `--provenance=false` stays, and no SBOM or attestation records the build
  environment. `DISABLE_AUTOUPDATER` stays.
- No board or machine name (`minipc-2.taild87368.ts.net`) in a label or a layer; it appears in workflow comments only.
- A test reads the built image's history and file list for those, and that each CLI's licence file is in its image.

## Trust

Every client bot runs in this image with its own harness login and GitHub token. Whoever can push the `:latest` tag decides what runs there, so
the push path is the whole trust: GitHub Actions, `main` only, two reviews of a key file (`.forgejo/workflows/`, `bin/keeper`, `deploy/` are on the
list in `docs/key-files.md`; the new GitHub workflow is added to it in unit 1). A client pulls the tag and trusts it at that moment.

## Units

Each is reviewed by the architect and the security engineer on its commit; the key files name the architect's verdict.
1. **The workflow.** The GitHub Actions workflow, `.dockerignore`, `docs/key-files.md`. A person sets the ruleset before the merge and makes the four packages
   public after the first run (said in the PR). Test: the image history and file list for the never-contain list.
2. **The client default.** The default name in `bin/keeper` and `bin/bot` (tied by a test); `docs/REFERENCE.md` (`BOT_HARNESS_REGISTRY` row),
   `docs/architecture.md`. Tests: no override gives the public name; an override wins; `localhost` still checks and builds nothing.
3. **The doc for a board outside the tailnet**: what it pulls and the one setting that changes it.

## Open

- **A person, once:** **first, before the merge,** set the ruleset (no branch but `main`, no tag, no bypass) on the GitHub repository, first in **Evaluate** mode: GitHub holds 100+ branches and tags the mirror pushed, so read the insights (which refs, any tag something depends on) before **Active**. Once active, each mirror sync has every non-`main` ref rejected there; the mirror shows those as failed refs, and `main` still updates; make the four GHCR packages public after the first run; check once that the mirror still syncs and that its credential has the `workflow` scope
  (fine-grained, limited to the mirror repository, kept only as the mirror credential), or add the workflow to GitHub by hand.
- **Whether to keep the Forgejo job's push to minipc-2.** It feeds the boards that set `BOT_HARNESS_REGISTRY` to it; the note keeps it.
