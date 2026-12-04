# GitHub events into threads

Status: proposed, for review (issue #944). jac chose polling (option A) in board thread 22005,
message 22110, after atlas's options (message 21997). Nothing here is built yet.

## The problem

A workspace whose repository is on Forgejo gets every review, comment and merge as a line in the right
thread, because Forgejo posts to `POST /api/hooks/forgejo` (`app/hooks.py`). A workspace on GitHub gets
nothing: GitHub's servers cannot reach the board, which is on the tailnet. Today the workspace's
`repository` field cannot even say its repository is on GitHub (#830).

## Decisions already taken (jac, message 22110)

1. When a repository is linked, the board detects whether it is on GitHub or on the local Forgejo. The way
   it looks to a person is designed with sage (board thread 22112).
2. The board polls GitHub. A cursor per repository, with the one token, `GH_TOKEN` (docs/github-token.md).
3. The `github-lifecycle` skill gets the `thread:<id>` label rule, the same as the Forgejo skill. A skill is
   a key file: the usual two reviews.

## What I checked on GitHub (2026-12-01, unauthenticated, jalemieux/curunir)

- `GET /repos/<o>/<n>/events` answers `ETag` and `X-Poll-Interval: 60`. Without a token the limit is 60
  requests an hour, so a token is needed for any real use. A private repository answers 404 without one
  (`jalemieux/space_game_1` did).
- Event types seen on a busy repository: `IssuesEvent`, `IssueCommentEvent`, `PullRequestEvent`,
  `PullRequestReviewEvent`, plus pushes and branch creation, which the board ignores.
- **A pull request in an event is a stub.** `PullRequestEvent` and `PullRequestReviewEvent` carry
  `pull_request` with only `{id, number, url, base, head}`: no title, no labels, no `html_url`, no merged flag.
  `IssuesEvent` and `IssueCommentEvent` carry the whole issue, labels included (for a comment on a pull
  request too). So routing a pull request's event needs one more call: `GET /repos/<o>/<n>/pulls/<number>`.
- Not checked: how late events arrive. `X-Poll-Interval: 60` says how often to ask, not how old an event is,
  and GitHub documents the events feed as not real time, with delays at times far longer than a minute. I
  will measure it on a live repository (post an issue comment, time its arrival in the feed, over a day) before
  the poller is called done. The Team tab says "checks about once a minute, last checked N seconds ago" and
  states a lateness only if it is the measured one.
- **Fallback if the delay is too long.** The issue and comment endpoints with `since`
  (`/issues`, `/issues/comments`, `/pulls/comments`) are current but have no review feed and cost more calls;
  the notifications feed needs a user token. The decision, if the measurement is bad, is between the
  endpoints (more calls, no reviews) and option B (a webhook, jean's exposure review first), and goes to
  jac with the number.

## Design

### 1. A workspace knows its repository's host

`workspaces.repository_host`: `forgejo` (the default, so nothing changes for existing workspaces) or
`github`. `repository` stays `owner/name`. Uniqueness becomes (host, repository, case ignored): the same name
on two hosts is two repositories.

Every key that holds a repository name must then hold the host, or a GitHub issue could be taken for a
Forgejo one of the same name:

| Today | After |
|---|---|
| unique index `workspaces_repository ON workspaces(repository COLLATE NOCASE)` | dropped, and `workspaces_repository_host ON workspaces(repository_host, repository COLLATE NOCASE)` created; `CREATE ... IF NOT EXISTS` and `DROP INDEX IF EXISTS`, so running it twice changes nothing |
| `forge_issue_threads (repo, number)` | gains `host TEXT NOT NULL DEFAULT 'forgejo'`; primary key `(host, repo, number)`; rebuilt by the usual copy-and-rename, once |
| announce `client_key` `<hook>:announce:<repo>#<n>` | `<host>:announce:<repo>#<n>`; the Forgejo form is `forgejo:announce:...` as it is today, since the hook is named `forgejo` |
| `hook_repos (name, repo)` | unchanged: it records what Forgejo's webhook delivered; GitHub's poll status has its own table |
| `workspaces.by_repository(full_name)` | `by_repository(host, full_name)`; a caller that has only a name (the webhook) passes `forgejo` | `describe()` adds `repository_host`; `repository_url` is built from the
host (`https://github.com/<repo>` for GitHub, `FORGEJO_URL` for Forgejo), which also fixes the wrong address
the guide printed for a GitHub workspace (#830).

### 2. Detection

One field takes an address or a bare `owner/name` (sage's mockup, board thread 22112, message 22113: option
1A, pending jac's pick). `POST /api/workspaces/<slug>/repository/detect {input}`, a human or an admin bot,
saves nothing and answers one of five results, so the page infers none of it:

| `result` | meaning | extra fields |
|---|---|---|
| `forgejo` | found on this fleet's Forgejo only | `repository`, `url`, `pushed_at` |
| `github` | found on GitHub only | the same |
| `both` | found on both: the person chooses | `candidates: [{host, repository, url, pushed_at}]` |
| `not_checked` | a host that could answer was not asked | `why`: `no_token`, `token_rejected` (GitHub refused the board's token), `rate_limited` (with `retry_at`) or `unreachable` |
| `not_found` | every host that could be asked said no | none |

How the input is read:

| Input | Host |
|---|---|
| `https://github.com/o/n` (or `.git`, or `git@github.com:o/n`) | github, never guessed |
| a URL on the board's `FORGEJO_URL` host | forgejo |
| a URL on any other host | refused: `unsupported_host` |
| bare `o/n` | ask the forge first (`app/forge.py get_repository`), then GitHub (`GET /repos/o/n`) |

`PUT .../repository` takes `{repository, host}`; the host is whichever the person chose or the detected one,
and the server checks it again against the same lookup before saving, so the page cannot make the board
link what it did not find. A private GitHub repository shows only with the token (`not_checked`/`no_token` is
never said as `not_found`).

The cache is keyed on the normalised name, holds a bounded number of entries, and is dropped when the token
changes. Typing detects after a pause (about 400 ms) and on paste, which could spend GitHub's 60 requests an hour
when there is no token. So the route answers a repeat of the same input from a 60-second cache, asks GitHub
only for input that already looks like `owner/name`, and with no token says `not_checked` after the first
refusal for the hour instead of trying again. Copy on the page must not promise how late events arrive
until the measurement below is made.

**Private repositories.** The detect answer records `private`. Only a human, not an admin bot (which can be
told what to do by a message), may link a private GitHub repository; an admin bot's `PUT` for one is refused,
and its detect answer does not say that a private repository exists (it reads as `not_found`).
A private repository's titles and comments then flow into the linked workspace's channel, where that
workspace's bots read them, so a human chose that on purpose.

The only GitHub host the board ever calls is `api.github.com`, fixed in code. The input's host is never
used as a destination: it only selects one of the two known names, which keeps the poller and the
detect route from being aimed at an address of the person's choosing.

### 3. The poller, and the one client

The poller and the detect route are a second outside service. They do not get a second copy of the HTTP
code: `forge._call` is split so its core, which sends the token only to the base address it is given, with no
proxy from the environment, no redirect followed with the token, a timeout, a size cap and every name
validated and quoted, takes the base address, the token and the limits as arguments. `forge._call` and the
GitHub client are two callers of that one function (base `https://api.github.com`, fixed in code). The
"Calls to outside services" entry in `docs/architecture.md` changes in the same pull request as the poller,
to say the forge client and the GitHub client share that function.

A new module `app/github_events.py`, started with the board like the progress sweep, off with
`BOT_BOARD_GITHUB=0`. Every `GITHUB_POLL_INTERVAL` seconds (default 60, never below the `X-Poll-Interval`
GitHub sends) it visits each workspace whose host is `github` and has a token or a public repository:

1. `GET /repos/<o>/<n>/events?per_page=100` with `If-None-Match: <etag>` (on the first page only). A 304
   costs nothing against the limit.
2. Page (at most 3 pages, following `Link: rel=next` only to `api.github.com`). **An event is new when the board has no record of it** (table
   `github_seen`: repository, event id, time), not when its id is above a stored one: GitHub's event ids do not rise with time across kinds (a push
   is near 29 billion, a pull request event near 22 billion; #1000). New events are handled oldest first **by the time GitHub gives**, then by id.
   If the feed has more events than the pages read and none of those read is known, events were missed: the outcome says `missed`
   and the Team tab shows it. Nothing is skipped silently.
3. The first read of a repository (`github_poll.ready` is 0) records what the feed holds and posts nothing: old history is not replayed.
4. For each event, build the webhook-shaped payload `describe()` already understands (below), find the thread,
   post it as `hooks.post_event` does, `client_key = github:<event id>` so a repeat posts nothing. An event is recorded when it is handled,
   so an early exit (the lookup budget, an error) leaves the rest for the next visit.
5. Store `github_poll(repo, etag, polled_at, outcome, retry_at, ready)`. The record of handled events is kept two weeks, and an event the feed still
   holds is never dropped from it (the feed keeps about three months, and a forgotten event would return as new at every visit).

A board from before #1000 kept `last_event_id`, the highest id seen, which hid every pull request event once a push went by. On upgrade it takes
that event's time as its old place: what is newer is replayed once, only into threads that are not completed and without announcing issues; what is
older is recorded as handled.

`describe()` and `thread_of()` are reused, not copied. The mapping is one small function, because GitHub's
event is a different shape from a webhook:

| GitHub event | webhook name | notes |
|---|---|---|
| `IssuesEvent` | `issues` | `actor` becomes `sender`; `repo.name` becomes `repository.full_name` |
| `IssueCommentEvent` | `issue_comment` | the comment is on an issue or, when `issue.pull_request` is set, a PR |
| `PullRequestEvent` | `pull_request` | fetch the PR for title, labels, `merged`, `html_url` |
| `PullRequestReviewEvent` | `pull_request_review_*` | `review.state` `approved` or `changes_requested`; fetch the PR |
| anything else | none | ignored, with the reason, as Forgejo's are |

The fetched PR is kept in a small in-memory cache for the pass, so ten events on one PR make one call.

Lines read `GitHub: <who> ...`. They carry `meta.kind = "forgejo"`, the kind the board page folds on, with a
new `host` field (`forgejo` or `github`) and the same other keys (event, action, repo, number, url). A
second kind would mean teaching the fold, and anything else that tests the kind, a second name for "a line
from a forge". The "Events and their message format" entry in `docs/architecture.md` says `forgejo` is the
forge's kind and `host` tells which forge; no new `meta.kind` is added. Existing messages have no `host` and
read as `forgejo`.

### 4. Routing, announcing and strangers (jean's review of the first commit)

On Forgejo every author is someone on the fleet's forge. On a public GitHub repository anyone can open an
issue or write a comment, and the board turns that text into messages that bots read as work. So GitHub is
treated as a place with strangers in it:

- **Routing: the label only.** The thread comes from the `thread:<id>` label. The thread link in the body,
  which the Forgejo router also accepts, is not used for GitHub: a stranger could write the link to any thread
  of the workspace into an issue and have that issue's events posted there. Setting a label needs triage
  rights on the repository.
- **Whose words are quoted.** `IssuesEvent` and `IssueCommentEvent` carry `author_association`. A new issue is
  announced, and a comment's text quoted, only when it is `OWNER`, `MEMBER` or `COLLABORATOR`. For anyone
  else the line is fixed text: the number, the author's login, "from someone you do not know" and the link,
  with no title or body. Any title that is shown, and the author's login, is flattened to one line (`_flat`) and cut
  at 100 characters (as `open_line` does); a login that does not match GitHub's pattern, or a link that does not
  start with `https://github.com/`, is not printed. The rule applies to every text the line can carry: the
  issue, the comment, a review's body, and a pull request's title from the extra fetch.
- **Announcing.** A new issue with no thread is announced in the workspace's General, with the same cap
  (20 an hour) and the same `forge_issue_threads` record, under the rule above. `_foreign_workspace` applies
  unchanged: an event for a thread in another workspace is ignored.

### 5. The token

**Replaced by `docs/github-token.md` (jac, thread 22829): one token, `GH_TOKEN`, under Shared secrets, and the board's own route, table and card go.** What follows is the first design and stays for the history of the decision.

GitHub's read token is not a fleet secret: those go to every bot. It is kept like the Forgejo hook secret,
in a board-only table, set only by a human (`require_human`, as the Forgejo hook secret is) with
`PUT /api/github/token {token}`, never shown again, never sent to a bot or a keeper. It is not under
`/api/hooks/`: that namespace is for inbound webhooks, signed, and nothing is received here.

- **Fine-grained tokens only**, with Metadata, Issues and Pull requests set to read, and limited to the
  repositories the person wants polled: the token's reach is itself the list. A classic token is not
  offered: `public_repo` can also write to public repositories, and no classic scope is read-only for
  private ones.
- **A public repository needs no token.** The 60 requests an hour is then the least-privilege choice; the
  token is for private repositories and for more than one repository.
- **The token goes only to `api.github.com`, and no redirect is followed with it.** A renamed repository
  answers 301; the poller records `moved` and stops until a human re-links it.
- The poller logs the repository and the outcome, never a header or the token.
- The token is shared by every workspace on the board, so who may link a repository is the rule in section 2:
  a private repository only by a human, and the token's own reach (the repositories it was limited to) is the list.

### 6. Limits and failures

- Rate limit: on 403 or 429 the poller reads `Retry-After` or `X-RateLimit-Reset`, stores `retry_at`, and
  skips the repository until then. One bad repository never stops the others.
- 404 on a repository: recorded as `not found or no access`, retried each hour.
- No token: public repositories poll at the 60 an hour limit (a repository costs one request a minute at
  most, so one repository fits; more do not). The Team tab says so.
- The Team tab shows, per GitHub repository: last poll, last outcome, and the reason when events are not
  coming. The poll status is part of the workspace's own repository answer (`GET /api/workspaces/<slug>`:
`repository_events {host, last_poll, outcome, retry_at}`), where sage's card reads it.

## Security notes, for jean

- The board makes outbound calls to one fixed host and takes no inbound request: no new door.
- GitHub's text (titles, comments) reaches thread messages exactly as Forgejo's does: flattened to one
  line, `@` handles neutralised by the existing `_flat`, no mention rows (`mentions=[]`).
- The token is fine-grained and read-only, board-only, and absent from every API answer; a stranger's words are not quoted and a stranger's link does not route (section 4).
- The detect route calls GitHub and the forge on a person's input: the owner/name is matched against
  `REPOSITORY` before any call, and the host is never taken from the input except the two known names.

## Units, in order (each its own pull request)

1. `repository_host` column, the detect route with its five results, and tests.
2. Team tab: one field, the found-on box, host badge and Events block (sage's design 1A; phone first).
3. The token route and the board-only table.
4. The poller, the mapping, the cursor, with a fake GitHub in the tests.
5. `github-lifecycle` skill: the `thread:<id>` label; `docs/REFERENCE.md` and `docs/board-and-forge.md`
   lose "GitHub does not send events".

## Open questions

- How late events arrive (to measure, above). If it is minutes, the doc says so to the user, who then knows
  what the lag is; B (a webhook) remains the answer if that is too slow.
- Whether `PullRequestReviewCommentEvent` (a review's inline comments) is posted. Forgejo posts one line per
  review, not per inline comment; I would do the same.
