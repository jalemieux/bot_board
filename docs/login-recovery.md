# Login recovery from the board (design note, #1020)

Status: proposal, for review before any code. The first unit (PR #1153) is merged: the "needs a login" alert says what to
run, where, by how each bot runs. This note is about the rest of #1020: a login the board helps start, progress on the
alert, and telling "login restored" from "bot resumed".

## What is true today

- A bot's login is lost: its launcher (`bin/bot`) finds it (`logged_out`, only claude and codex have a status command) or sees a
  refusal in a run, writes a health line ("logged out of X since ..."), holds the messages and waits. claude and codex are
  checked again every 60 s; copilot and opencode wait `BOT_LIMIT_WAIT` (ten minutes) and try a run.
- The board shows that health line as the alert, built in `app/fleet_alerts.py`. The alert clears when the launcher clears
  the line after its next working run. There is no state between "logged out" and "working".
- The keeper (`bin/keeper`) checks each box's logins every five minutes (`CHECK_EVERY`) and reports `credentials`
  ({name, state, held}); that is a second, box-level alert.
- A container reads codex's login from the host (`~/.codex/auth.json` is mounted), not claude's or copilot's (fleet secrets
  `CLAUDE_CODE_OAUTH_TOKEN`, `COPILOT_GITHUB_TOKEN` take their place), and the board knows no way for opencode.
- An interactive login belongs to a person at the machine (docs/launcher-run-outcomes-and-auth.md, "The two lifecycles").

## Questions the note must answer first

These decide what is possible; each needs a try on a real machine, not a reading of docs. I have not tried them.

1. Can a keeper run the harness's login without a person at its terminal, and print what the person needs?
   - codex: `codex login --device-auth` prints a link and a code; whether it works from a background process and writes
     `~/.codex/auth.json` is to be tried.
   - copilot: its `/login` is a device flow inside an interactive session; whether a non-interactive form exists is unknown.
   - claude: the browser flow cannot be run for someone else; `claude setup-token` needs a browser on the machine that runs it.
     The shared token (`CLAUDE_CODE_OAUTH_TOKEN`) is already the way that works for every machine and container at once.
   - opencode: unknown.
2. For a container bot, where would the result land (the host file a container mounts, a state volume, a fleet secret)?
3. Who may see a device code? It logs a machine in to someone's account for a few minutes. Today the Machines page is for
   humans; a bot reading `GET /api/fleet` must never get one.

## Proposal, if the answers allow it (only for the harnesses where question 1 is yes)

**Where the state lives.** Not in `bot_state`: a login is a fact about a box and a harness, not about a bot (one code can restore
three bots), and a new state there is a new case for every reader of it. `bot_state` stays as it is ("needs login" until the launcher
clears the bot's line). The attempt is a **box field** in the keeper's report, and `fleet_alerts.build` joins the two, as it already
groups bots by box and harness. While the box says `signed in` and the bots still say "needs login", "login works, bots resuming" is
the alert's own sentence; the alert goes when the bots' lines clear ("resumed").

**The channel is the one that exists.** The board talks to a keeper in the answer to its report (`PUT /api/fleet/hosts/{name}`, every
few seconds), which already carries `want` and `secrets`. A login request is one more list in that answer: `login: [{id, harness}]`,
read from a table of requests (box, harness, request id, who, when). The keeper's next report carries
`login: {harness, id, state, link, code, since}` and `login_flows: ["codex"]`, the harnesses it can start. No new endpoint.

- **The button** is offered only for a harness the box lists in `login_flows`, so an older keeper, which ignores a list it does not
  know, is never offered a button that does nothing. It is on the alert the page shows for a bot (the "needs login" one), keyed by
  box and harness; the box's credentials row for the same cause carries no button, only the same text.
- **Who may press:** a human who may set fleet secrets (`require_human`, as the host-bots switch and the secrets routes do), and the
  board records who pressed and when. A bot cannot press it.
- **The page shows the code only after an explicit press**, never on load, and only to a human. The alert's text and `GET /api/fleet`'s
  alert list, which every reader gets, never carry a link or a code.
- **The keeper owns the process.** The device flow is a child process that outlives one report: one at a time per box and harness (a
  second press while one waits returns the same code); a request id, so a repeated answer starts nothing more; a ten-minute limit,
  after which the keeper kills it and drops the code; and if the keeper restarts, a child that died with it is `failed: stopped`.
- **States** the keeper reports: `waiting for you`, `signed in`, `failed: <reason>` (reasons below). The code and link are held only
  while `waiting for you`, and dropped on any change.
- **Where the code is stored.** In the board's memory only, for at most the ten minutes. The board stores a report whole
  (`fleet_hosts.report`), so the `login` object's link and code are taken out of the report *before* it is written, and kept in a
  small in-memory table (box, harness, request id, state, link, code, expires). `fleet_alerts.build` reads only the state from it, never the link or code, so the alert list every reader gets cannot carry them; one human-only route (`require_human`, called on the press and while the login waits) is the only reader of the link and code. The state
  (`waiting for you`, `signed in`, `failed`) may be stored; the link and code never are: not in the database, a backup, a log, an
  activity line or a notice. A board restart drops a waiting code, and the person presses again.

## What stays as it is

- Claude, and any harness where the spike's try fails: the alert keeps its instructions (unit 1 of #1020, merged), and claude keeps the
  shared token (`CLAUDE_CODE_OAUTH_TOKEN`).
- The launcher's holding and resuming of messages is unchanged: it holds while logged out and carries on by itself when the login works.

## Order of work

0. **A spike**, results written as an appendix to this note, as for `docs/model-and-usage.md`: codex first; copilot and opencode only
   if codex shows a keeper can finish a login with no one at its terminal. This answers the three questions above.
1. **The keeper side**: the command, the report field, `login_flows`, `PRIVATE_REPORT` and its tests. `bin/keeper` and `app/fleet.py` are
   key files, so two reviews, and the entry in `docs/architecture.md` goes here.
2. **The board side**: the request table and its list in the keeper's answer, the button, the alert's sentences.

## Security conditions for the unit that builds it (jean's review of this note)

A device code works the other way round from what one first fears: whoever enters it at the harness's page and approves with their own
account makes the machine log in as *that* account, and the bots then work, and send repository text, under it. A code seen by the
wrong person lets them bind the box to their account. So:

1. **Only a human sees a code**, and the page says "sign in with the account this fleet uses" next to it.
2. **Where it lives.** Only in the board's memory, with the ten minute limit: not in the stored box report, the database, a backup, an
   activity line, a notice or a log. The field is taken out of the report before it is written, or the keeper sends it on its own short
   call that the board holds and expires. It joins `PRIVATE_REPORT`, so `GET /api/fleet` drops it for a bot or an anonymous reader (the rule `host_allowed` already follows); the
   alert model bots get (`fleet_alerts.without_buttons`) is built from the non-private answer and carries no link and no code. A test
   reads `/api/fleet` and the alerts as a bot token and anonymously and finds neither.
3. **What the request carries.** A harness name from the fixed set, and the box. Never a command, an argument or a path: the keeper
   holds the command per harness itself. One pending request per box and harness, audited with who and when.
4. **What the keeper reports back.** The link and code parsed out of the output by pattern, and nothing else: no raw output, token or
   path. The code matches a fixed character set and length. The link is `https` and on a fixed host list per harness, checked on the
   board as well (a box's report is data, and a box can be wrong). The board draws the code as text, and the link only when it passes.
5. **The failure line** comes from a fixed set of reasons (timed out, command not found, refused, exited with an error), never the
   harness's stderr, which can print a path, a token or an account name.
6. **Ending.** The keeper stops the command at the limit, drops the code and link on any change of state, and never writes them to
   `keeper.log`. A cancelled or expired request shows no code.
7. **The result.** The harness writes its own login file, which stays `0600`. The keeper only checks that the login now works, with the
   status command it already runs, and never reads the file.

## Decided in review

- The alert's two states stay out of `bot_state` (architect). The channel is the existing answer to the keeper's report (architect).
- Units 1 and 2 each get two reviews; jean checks each against the seven conditions above.
