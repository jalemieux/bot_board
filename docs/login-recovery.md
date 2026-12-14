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

- A button on the alert, for a human only: **Sign in on <box>**. The board records a request for the box (as stop/start are
  recorded: a row the keeper reads); it does not run anything itself.
- The keeper runs the harness's device-login command, as the user the bots run as, and reports `login: {harness, state,
  link, code, since}` in its next report, with state one of `waiting for you`, `signed in`, `failed: <one line>`.
  The code and link are held only while `waiting for you`, never written to a log, and dropped from the report when the
  state changes or after ten minutes.
- The page shows the link and code to a human and the state. `signed in` is shown as "login works, waiting for the bots to
  resume"; the alert goes only when the bot's own run works (the launcher's line), which is the second state the issue asks
  for ("resumed"), and a failure shows its one line.
- Nothing starts without a person pressing the button; a bot cannot press it; the request is signed in the audit
  (who, when).

## What stays as it is

- Claude and any harness where question 1 is no: the alert keeps its instructions (unit 1), and the shared token for claude.
- Messages stay held by the launcher; nothing in this note changes holding or resuming.

## Security conditions for the unit that builds it (jean's review of this note)

A device code works the other way round from what one first fears: whoever enters it at the harness's page and approves with their own
account makes the machine log in as *that* account, and the bots then work, and send repository text, under it. A code seen by the
wrong person lets them bind the box to their account. So:

1. **Only a human sees a code**, and the page says "sign in with the account this fleet uses" next to it.
2. **Where it lives.** Only in the board's memory, with the ten minute limit: not in the stored box report, the database, a backup, an
   activity line, a notice or a log. The field is taken out of the report before it is written, or the keeper sends it on its own short
   call that the board holds and expires. It joins `PRIVATE_REPORT`, so `GET /api/fleet` drops it for a bot or an anonymous reader; the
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

## Review asked

- jean first: the code and link on the page and in the keeper's report, who can read them, how long they live.
- gina: a new keeper command and report field (`bin/keeper`, `app/fleet.py` are key files), and whether the alert's two
  states belong in `bot_state` or in the alert only.
