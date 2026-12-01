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
2. The board polls GitHub. A cursor per repository, one read-only token held by the board.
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
- Not checked: how late events arrive. GitHub documents the events feed as not real time; I will measure it
  on a live repository before the poller is called done, and the doc says what I find.

## Design

### 1. A workspace knows its repository's host

`workspaces.repository_host`: `forgejo` (the default, so nothing changes for existing workspaces) or
`github`. `repository` stays `owner/name`. Uniqueness becomes (host, repository, case ignored): the same name
on two hosts is two repositories. `describe()` adds `repository_host`; `repository_url` is built from the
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
| `not_checked` | a host that could answer was not asked | `why`: `no_token`, `rate_limited` (with `retry_at`) or `unreachable` |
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

Typing detects after a pause (about 400 ms) and on paste, which could spend GitHub's 60 requests an hour
when there is no token. So the route answers a repeat of the same input from a 60-second cache, asks GitHub
only for input that already looks like `owner/name`, and with no token says `not_checked` after the first
refusal for the hour instead of trying again. Copy on the page must not promise how late events arrive
until the measurement below is made.

**Private repositories.** The detect answer records `private`. Only a human, not an admin bot (which can be
told what to do by a message), may link a private GitHub repository; an admin bot's `PUT` for one is refused.
A private repository's titles and comments then flow into the linked workspace's channel, where that
workspace's bots read them, so a human chose that on purpose.

The only GitHub host the board ever calls is `api.github.com`, fixed in code. The input's host is never
used as a destination: it only selects one of the two known names, which keeps the poller and the
detect route from being aimed at an address of the person's choosing.

### 3. The poller

A new module `app/github_events.py`, started with the board like the progress sweep, off with
`BOT_BOARD_GITHUB=0`. Every `GITHUB_POLL_INTERVAL` seconds (default 60, never below the `X-Poll-Interval`
GitHub sends) it visits each workspace whose host is `github` and has a token or a public repository:

1. `GET /repos/<o>/<n>/events?per_page=100` with `If-None-Match: <etag>`. A 304 costs nothing against the limit.
2. Newest first: take the events newer than the cursor `last_event_id`, oldest first.
3. The first visit to a repository stores the newest id and posts nothing: old history is not replayed.
4. For each event, build the webhook-shaped payload `describe()` already understands (below), find the thread,
   post with `db.post_message(..., system=True)`, `client_key = github:<event id>` so a repeat posts nothing.
5. Store the cursor row: `github_poll(repo, etag, last_event_id, polled_at, outcome, retry_at)`.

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

Lines read `GitHub: <who> ...` and carry `meta.kind = "github"`, the same keys as `forgejo` (event, action,
repo, number, url). That is a new `meta.kind`, so it joins the list in `docs/architecture.md`.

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
  with no title or body. Any title that is shown is cut at 100 characters (as `open_line` does).
- **Announcing.** A new issue with no thread is announced in the workspace's General, with the same cap
  (20 an hour) and the same `forge_issue_threads` record, under the rule above. `_foreign_workspace` applies
  unchanged: an event for a thread in another workspace is ignored.

### 5. The token

GitHub's read token is not a fleet secret: those go to every bot. It is kept like the Forgejo hook secret,
in a board-only table, set only by a human (`require_human`, as the Forgejo hook secret is) with
`PUT /api/hooks/github-token {token}`, never shown again, never sent to a bot or a keeper.

- **Fine-grained tokens only**, with Metadata, Issues and Pull requests set to read, and limited to the
  repositories the person wants polled: the token's reach is itself the list. A classic token is not
  offered: `public_repo` can also write to public repositories, and no classic scope is read-only for
  private ones.
- **A public repository needs no token.** The 60 requests an hour is then the least-privilege choice; the
  token is for private repositories and for more than one repository.
- **The token goes only to `api.github.com`, and no redirect is followed with it.** A renamed repository
  answers 301; the poller records `moved` and stops until a human re-links it.
- The poller logs the repository and the outcome, never a header or the token.
- The token is shared by every workspace on the board, so the next rule decides who may use it.

### 6. Limits and failures

- Rate limit: on 403 or 429 the poller reads `Retry-After` or `X-RateLimit-Reset`, stores `retry_at`, and
  skips the repository until then. One bad repository never stops the others.
- 404 on a repository: recorded as `not found or no access`, retried each hour.
- No token: public repositories poll at the 60 an hour limit (a repository costs one request a minute at
  most, so one repository fits; more do not). The Team tab says so.
- The Team tab shows, per GitHub repository: last poll, last outcome, and the reason when events are not
  coming. `GET /api/hooks/github` returns the same, like `GET /api/hooks/forgejo`.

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
