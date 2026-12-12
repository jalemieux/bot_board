# One GitHub token: `GH_TOKEN`

**Status: decided by jac** (board thread 22829, message 22911: "one gh token, and for now the user is responsible for creating it
and assigning it the correct roles"). Units 1 and 2 are built; unit 3 (the check and the skill sentence) is built in #993, with the behaviours below untried against a real token (see "Rollout", 3). It replaces section 5 of `docs/github-events.md`
(the board's own read-only token); the rest of that note stands. Current state is read from the code on `main`.

## The problem and its cause

A person who wants GitHub to work meets two places that take a GitHub credential, and each says nothing of the other
(issue #988). The board's own token (`PUT /api/github/token`, the "GitHub token" section of the Configuration page, table
`github_token`) was made read-only and board-only on purpose, so no bot ever receives it. The bots' token, `GH_TOKEN`,
is a fleet secret that every bot gets, so it has to write. The split is safe and the cost is two tokens, two sets of
permissions and a mistake that shows late: a read-only token in `GH_TOKEN` fails when a bot opens a pull request.

## The decision

**One token, `GH_TOKEN`, under Shared secrets.** The person creates it on GitHub, limits it to the repositories to use, and
gives it its permissions. The bots write with it, and the board reads with it. The board's separate token goes. There is no
optional second token for now (the idea, if it is wanted later, is `GH_READ_TOKEN`, as `FORGEJO_READ_TOKEN` is for Forgejo).

This is a replacement, not a fallback: one way to give the board GitHub access, not "its own token if set, else `GH_TOKEN`".

## What changes

1. **Where the board takes the token.** `github.token()` asks the fleet for `GH_TOKEN`, the way `fleet.forge_token()` asks for
   `FORGEJO_TOKEN`. `app/github.py` does not read the secrets table itself.
2. **What goes.** `GET`, `PUT` and `DELETE /api/github/token`; `set_token`, `clear_token`, `status`; the table `github_token`; the
   "GitHub token" card and section of the Configuration page. A person adds or changes the token where every fleet secret is set.
3. **A change of token is noticed where it is read.** The board remembers a short hash of the token it last used. When the value
   differs, it forgets the rate counters and the lookup cache (`forget_limit()` and the cache in `repo_detect`), as the old route did.
   No route of the fleet secrets has to know about GitHub.
4. **What the person is told.** `no_token` and `token_rejected` stay as the outcomes of detection and polling. Their words say:
   set `GH_TOKEN` under Shared secrets, with the permissions listed once, where the name is typed (unit 2).
5. **The classic-token rule goes.** The board refused a classic token because it can also write. `GH_TOKEN` is the bots' write
   token, so a classic one is the person's choice; `SECURITY.md` already tells them to give it the narrowest scope. The board makes no
   judgement on the kind.
6. **What the board still never does: write to GitHub.** `app/github.py` makes only `GET` calls to `api.github.com`, and no redirect is
   followed with the token. A test pins both: no method other than `GET` in the client, and the host fixed. The token holds write power
   now, so the pin is what keeps the board's use of it read-only.

## A token already saved in the old section

A board that has one has a row in `github_token`. It must not become `GH_TOKEN` on its own: it is read-only, `GH_TOKEN` goes to every bot,
and a read-only value there would shadow a bot's own `gh` login and fail at the first pull request, far from the cause.

At the first start after unit 1, once (a marker in `registry_meta`):

- the row is deleted and the table dropped: the value cannot be shown or reused, so keeping it only keeps a secret at rest;
- the board posts one notice to the humans and shows one item on the bell until `GH_TOKEN` is set: "The board's separate GitHub
  token is gone. Set `GH_TOKEN` under Shared secrets (a fine-grained token, with the permissions listed there). Until then GitHub
  repositories are not read."

Until `GH_TOKEN` is set, a linked GitHub repository polls as `no_token`: public ones still work at 60 requests an hour, private ones
read `not checked`, as today with no token. Nothing is lost that the person did not already have to re-enter.

## What it opens (for the security review)

- **The board process holds a token that can write.** It already stores fleet secrets and hands them to bots; what is new is that
  the board itself puts this one in an outbound request. The `GET`-only pin and the fixed host (section 6, above) are the guard. The
  token is never logged, never in an answer, never in an error text.
- **The token's reach is what the person chose.** A classic token sees every repository of its owner, so detection could name
  private repositories beyond those the person meant to share. The rule stays as it is: a private repository is linked only by a human.
- **One hourly allowance for the board's reads and the bots' `gh`.** The board's relative reserve (`github.low()`) already leaves
  room; a busy fleet can slow the poll, and the poll can slow a bot's call. It is a cost, named here, not a bug.

## What the board can and cannot see of a token

The old section checked a token with GitHub when it was saved. A shared secret is stored without a check, so a wrong token would be
accepted in silence. The board checks `GH_TOKEN` instead, on request, and this is what GitHub lets it see. **These points are from GitHub's
documented behaviour and my reading of it; each is checked against a real token in unit 3 before the page says it.**

- **Whether the token is valid.** A `GET` with it answers 401 when it is wrong, expired or revoked. Visible.
- **Which repositories it reaches.** A fine-grained token lists the repositories it was limited to (`GET /user/repos`), and a
  `GET /repos/<owner>/<name>` tells whether one is among them. Visible.
- **Whether it can read each area the board needs: Metadata, Issues, Pull requests.** One `GET` per area on a repository (`issues?per_page=1`,
  `pulls?per_page=1`) answers 200, or 403 with the permission the call needed. Visible, as a read probe.
- **Whether it can write: not visible.** GitHub does not return a fine-grained token's permissions. The only way to know a write permission
  is to use it, and the board makes no write call (a deliberate bad request to see whether GitHub answers 403 or 422 would be a write method
  with a write token, and relies on GitHub's order of checks: not done). So a missing write permission shows only when a bot first writes.

What the check tells the person, in words that match: one row per repository (a chip, the repository and its workspace, and under it
"GH_TOKEN can read Metadata, Issues and Pull requests", or the area it cannot read), a count of the other repositories it reaches, and one
closing line: "Whether it can write cannot be checked; a missing write permission shows when a bot first pushes, opens or labels." The
hint under the name field says the same about writing. (Built in #993; the closing line is said once, not in each row.)

**Where it runs.** A human-only `GET /api/github/check` (the old route was `/api/github/token`, and does not come back): it uses
`github.token()`, makes only `GET` calls, answers the four results above and never the token, with each linked GitHub repository as a row.
The Shared secrets page calls it after saving `GH_TOKEN` and from a "Check" button on that row. The fleet's secret routes do not know about
GitHub: the page does the second call, so no component reaches into another.

**A bot that gets a refusal says so.** The `github-lifecycle` skill gains one sentence: if `gh` answers "Resource not accessible by personal
access token", say in the thread which action failed and that `GH_TOKEN` lacks that permission, and ask a human. That is a key-file edit
(`docs/skills/github-lifecycle/SKILL.md`), in unit 3, with the registry step the skill note names (or none, once the lookup of
`docs/where-files-live.md` serves it).

## Rollout

1. **The board reads `GH_TOKEN`; the old route, card and table go; the one-time notice.** Words say only where to put the token.
   Key files: `docs/architecture.md` (the Secrets entry that names the board's GitHub token) and `docs/github-events.md` (section 5
   marked as replaced). Reviews: architect and security engineer; the security review matters most here. Tests it carries (jean's
   conditions, each a test): exactly one `outbound.request` call in `github.py`, with the literal `GET`; no token or `Authorization`
   header in any answer, log line or `GitHubError`; `GH_TOKEN` read only from `github.py` through the fleet function, as `forge_token`
   is; the hash that notices a change of token is kept in memory only; an admin bot is still shown no private repository.
2. **The texts.** The permissions listed once, where the name is typed, and what fails if one is missing; the Repository card and the
   Events line point at Shared secrets and one name; #988 goes. The list (Contents, Issues and Pull requests at read and write,
   Metadata read) is **untried against a real token**: a person creates one and runs a pull request end to end before the text is printed.
3. **The check.** `GET /api/github/check` and its use on the Shared secrets row, as above, and the skill sentence. After unit 2, so the
   words it shows are the ones already printed. Key file: `docs/skills/github-lifecycle/SKILL.md`. Reviews: both; the security engineer
   looks at the route (human-only, read-only, the token never in an answer). Conditions for the route and the skill sentence (jean):
   the route takes the permission that setting a fleet secret takes, and has no row for a workspace the caller may not manage; it answers the
   linked repositories plus a count, never the token's list of repositories; from each probe it keeps the status code and one permission header,
   never a body, and permission names come from a fixed set; the rows are capped, the `github.low()` reserve applies, and repeated calls are
   coalesced; and the skill sentence forbids `gh auth token`, `--show-token` and printing the environment.
   **The optional "Check a repository" field** (sage, jean): the route takes an optional `repository`, probed by the one function that
   probes a linked repository, and the typed name goes through the parser and lookup the board already has (`repo_detect`,
   `github.get_repository`), so there is no second parser. Conditions: the same caller as the rest of the route (a person who may set a
   fleet secret, not a bot); the syntax check is the existing parser's (`repo_detect.parse` ends in `workspaces.REPOSITORY`: both parts start with a
   letter or digit and allow only letters, digits, `.`, `_` and `-`, up to 100 characters, so `.` and `..` cannot pass), used as it is, with each part sent
   to GitHub percent-encoded as `github.get_repository` does; "human-only" for the route and the field means a person who may set a fleet
   secret, not any human; the same probes, fixed permission names, cap, `github.low()` reserve and coalescing (keyed by
   the typed name); the answer is shown to the asker, not stored, never logged with the token, and the name is echoed as text only. A
   repository the token does not reach and one that does not exist both answer "not reached" (GitHub says 404 for both), so the field
   cannot confirm that a private repository exists. It is built after the check itself.

