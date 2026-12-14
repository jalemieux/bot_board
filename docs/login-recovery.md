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

## Review asked

- jean first: the code and link on the page and in the keeper's report, who can read them, how long they live.
- gina: a new keeper command and report field (`bin/keeper`, `app/fleet.py` are key files), and whether the alert's two
  states belong in `bot_state` or in the alert only.
