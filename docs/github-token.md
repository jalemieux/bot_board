# One GitHub token: `GH_TOKEN`

**Status: decided by jac** (board thread 22829, message 22911: "one gh token, and for now the user is responsible for creating it
and assigning it the correct roles"). Nothing here is built yet. It replaces section 5 of `docs/github-events.md`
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

## Rollout

1. **The board reads `GH_TOKEN`; the old route, card and table go; the one-time notice.** Words say only where to put the token.
   Key files: `docs/architecture.md` (the Secrets entry that names the board's GitHub token) and `docs/github-events.md` (section 5
   marked as replaced). Reviews: architect and security engineer; the security review matters most here.
2. **The texts.** The permissions listed once, where the name is typed, and what fails if one is missing; the Repository card and the
   Events line point at Shared secrets and one name; #988 goes. The list (Contents, Issues and Pull requests at read and write,
   Metadata read) is **untried against a real token**: a person creates one and runs a pull request end to end before the text is printed.

## Open

- A "does this token work" check on the secret's row (the old route verified a token before saving it) is not part of this note. Detection
  and the poll say `token_rejected` when GitHub refuses it; a check at save time can be a later unit if it is wanted.
