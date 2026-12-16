# A bot's model and effort, and what its runs use

**Status: proposal.** For #1042 (the model and the effort of a bot) and #1041 (the tokens a bot's runs use), asked for by jac in board
thread 25728. Nothing here is built. The current state is read from the code on `main` (`bin/bot`, `app/fleet.py`). The one question that
is jac's is at the end.

## The problem and its cause

Today only an OpenCode bot takes a model, and it is kept on the box, not on the board: `bot opencode-set <handle> --model ...` writes
`opencode-model` into the bot's state directory. A Claude, Codex or Copilot bot runs on its harness's default, and no page says which.
So the board cannot say what a bot runs on, a manager cannot change it from the Team tab, and nothing records what a run cost.

The launcher already reads each run's structured result (`classify_run`: Claude's `--output-format json` result object, Codex's and
OpenCode's JSON events) and records every run in `$STATE/runs.jsonl` and `$STATE/last.json`. The facts are there; none reach the board.

## What I know and what I have not checked

The three decisions below do not depend on the harnesses' details, but the launcher code does. **Unit 0 is a spike that fixes them before any
code is written**: one real turn of each harness, and what it writes into the note's appendix.

| | model flag | effort | usage in the structured result |
|---|---|---|---|
| claude | `--model <alias or full name>` | `--effort low\|medium\|high\|xhigh\|max` (`low` on sonnet and `medium` on opus accepted, appendix A.2; the others not yet tried) | `usage` of this invocation on a one-call turn (per call, in `iterations`, until a tool turn is seen); `total_cost_usd` and `modelUsage` cumulative over a resumed session (appendix A.2) |
| codex | `-m <model>` (on `exec` and on `exec resume`, appendix B) | `-c model_reasoning_effort=<level>`; the model catalog lists `low`, `medium`, `high`, `xhigh`, and on most models `max`, `ultra` (appendix B; no real turn yet) | `turn.completed`'s `usage`: `input_tokens` (the cached ones included), `cached_input_tokens`, `cache_write_input_tokens`, `output_tokens`, `reasoning_output_tokens`, **the session's running total, not the turn's** (observed on a real bot, appendix B.1) |
| opencode | `--model provider/model` (kept today) | a variant, to check | token counts per step, to check |
| copilot | `--model`, to check | to check | possibly none: its `-s` output may report nothing |

A harness that reports no usage is shown as "not reported", never as zero.

The spike also answers four questions the pages depend on, for each harness: (a) which models and which efforts are stable options to offer, and
for effort whether the harness takes one at all; (b) whether a resumed session (`--resume`, `exec resume`, `--session`) accepts a different
model and keeps working, which decides whether "uses it from its next run, the session stays" is true or a change needs a new session (and
the dialog must say so); (c) whether a harness can be set at all by the board; (d) which flags the launcher passes. Nothing in the pages' copy
claims one of these until the spike has.

## The plan

### 1. One value, three layers, one lookup

A bot has a `model` and an `effort`. They are set in two places and read in one:
- **the bot's own** (a manager on the Team tab, `PUT /api/fleet/bots/<handle>/model {model, effort}`; two columns of `fleet_bots`, added by
  the pattern `EXTRA_COLUMNS` already follows for `claims` and `runs`);
- **its role's default** (the profile: two fields beside `takes_new_work`, set in the registry like the rest of a profile and carried in a
  shipped profile's frontmatter);
- else **the harness's own default**, which is what runs today and is shown as "the harness's default".

The lookup is one function in `app/fleet.py`, `model_of(handle) -> {model, effort, from: bot|role|default}`: the bot's value, else the
profile's, else none. `GET /api/me` carries it, exactly as it carries `runs`, so the launcher reads it at each run (`decide_run` is the
example) and **a change takes effect at the next run, with no restart and no new session**. This is jess's proposal (the role carries the
default, a bot overrides it); I recommend it, and it is jac's to confirm.

An OpenCode bot's `opencode-model` file stays working for a board that has no value for it (a launcher and a board of different ages): the
board's value wins, the file is read only when the board has none. `bot opencode-set` keeps its job of writing the OpenCode *configuration*.

### 2. What reaches the command line, and what the pages read

`effort` is a word from a list the board holds per harness (one table in `app/fleet.py`; the page offers exactly those; the route refuses
others). The launcher maps the word to the harness's flag in one function, `harness_model_args <harness> <model> <effort>`, and a test reads
`bin/bot` to see that every word of the list is handled (the way `WAITS` is tied to the launcher's sentences). A word the launcher does not
know runs the harness's default and says so in the run's record.

`model` is free text because the harnesses' model names are: the route accepts `^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}$` (no leading `-`, no
space), and the launcher passes it as one quoted argument after `--model`/`-m`, never through `eval` or an unquoted expansion. A manager
who can set it already decides who can post on the board; the check is for a typo and for argument injection, not for trust.

**What the board can set is data, not text in a page.** The per-harness table (`app/fleet.py`) says for each harness whether the board sets a
model, and the list of efforts it offers (empty: the board sets no effort). A harness the board cannot set (copilot, if the spike finds that) has
empty entries, the route refuses with "the board does not set the model of a copilot bot", and the pages read the table from one read route, so
the lists and that sentence are written once. The dialog for such a bot says "Not available for copilot", as sage drew it, and its fact line says
the board does not set it; it never shows "default" as if the board knew which model that is.

Who may set it: the permission that sets `claims` and `runs` (a manager of the bot's workspace), and the registry's writers for a role's
default.

### 3. Usage: counted once, kept small

The launcher reads usage off the result it already classifies and, at the end of each run, posts one record to the board:
`POST /api/me/usage {run_id, harness, model, input, output, cache_read, cache_creation, reasoning, outcome, at}`, each field optional but the first
two. There is no cost field: claude's `total_cost_usd` is cumulative over a resumed session (appendix A.2). The board keeps it in one table, `usage_runs`, with the primary key `(handle, run_id)`, so a repeat is ignored.

- **Once.** `run_id` is made by the launcher at the start of each harness invocation and written to `runs.jsonl`. A post that fails (the board
  down) stays in a spool file in the bot's state directory and is sent again at the next run; the key makes the repeat harmless. A run that
  the launcher retries (`retry`, `session_lost`) is a new invocation with a new id: each paid for.
- **Not a price table.** The board records what the harness reports (tokens; no cost is kept) and does not turn tokens
  into money: a price list in the code would be a second source that drifts. A page that shows money says "as the harness reports it".
- **Bounded.** A bot may post only for itself, one record per run, each number capped; the table is pruned after 90 days into `usage_days`
  (one row per bot, harness, model and day, the sums), which is what the roll-ups read. Days are UTC.
- **Who reads it.** `GET /api/usage?by=bot|workspace|model|day&since=` for a human who manages the workspace (all workspaces for the
  fleet's admin); a bot reads its own. Nothing about usage goes on the open `/api/status`.

### 4. The pages

The Team tab shows each bot's model and effort and where they come from (bot, role or default), and sets them (sage's mockup for #1042: the
drawer's facts and one dialog with "the role's default" or "a choice for this bot only"; the add-bot form's "from the role"; the role's page with
"N bots follow it, one has its own choice: @handle", which is a count over `fleet_bots` and the profile; the phone as one column). The
launcher writes the model it ran with into `runs.jsonl` in unit 2, so "last run used: ..." can be shown before the usage table exists. The usage view
is a later unit, after the numbers have been collected for a while.

## What stays compatible

- A launcher older than the change ignores `model` and `effort` in `/api/me` and runs as today. A board older than the launcher answers
  404 to the usage post: the launcher ignores it and keeps nothing spooled for a board that never accepts it (one try per run, then drop).
- The columns and the fields are added by the migration pattern in `docs/architecture.md` (`PRAGMA table_info`, then `ALTER`), and a missing
  value reads as "the harness's default".
- A role's default changes no bot that has its own value.

## Security

Conditions from jean's review of the first commit, each a test in the unit that builds it:
- **The model, whatever its source.** The pattern is checked by the launcher for every source (the bot's value, the role's default, the legacy
  `opencode-model` file), by `model_of`, and by the route; a value that fails is not passed and the run uses the harness's default, with a note
  in `runs.jsonl`. The bot's own value records who set it and when (`model_by`, `model_at`), as `runs` does.
- **Usage a bot posts.** `run_id` is capped in length; the number of records a bot may post per hour and per day is capped (a 429, and the launcher
  drops the record); the board stamps its own receive time and clamps the bot's `at` to a window around it; `harness` and `outcome` come from fixed
  lists; every number is finite, non-negative and capped; the spool file is `0600`, size-capped, and drops the oldest.
- **Roll-ups** are scoped to the workspaces the caller manages; the fleet's admin sees all.
- **Usage decides nothing.** A test fails if code outside the usage routes and the usage view reads `usage_runs` or `usage_days`.

- The model string reaches a command line: the pattern above, one quoted argument, no leading dash, tested with a crafted value.
- A bot posts its own usage and could post false numbers; they are labelled as reported by the bot's launcher, are never used to decide anything
  automatically, and a person who budgets from them should know that. A cap on spending is not part of this.
- The record carries no prompt, no reply and no token of any kind.

## Units, in order

0. **The spike**: each harness, one real turn; fill the table above and the appendix; a person or a bot with each harness logged in.
1. **The value and the lookup**: columns, profile fields, `model_of`, `GET /api/me`, the route, the effort table. Key file: `app/fleet.py`.
2. **The launcher**: `harness_model_args`, reading the value at each run, the model in `runs.jsonl`. Key file: `bin/bot`.
3. **The Team tab**: set and show (needs sage's mockup).
4. **Usage collection**: `run_id`, extraction per harness, the spool, `POST /api/me/usage`, `usage_runs` and its pruning. Key file: `bin/bot`.
5. **The usage view** and the roll-up route.
6. **The records**: `docs/architecture.md` (storage, flows), `docs/REFERENCE.md`.

Each unit is reviewed by the architect and the security engineer on its commit; units 1, 2 and 4 touch key files, so the verdict names them.

## For jac

Should the model and effort be set **per bot with a role default** (my recommendation, as jess proposes), or only per bot, or only per role?


## Appendix A. The claude part of the spike (unit 0, #1046): what is known, and what still needs a logged-in turn

**Update 2026-12-10:** jac ran the snippet below on a logged-in machine. Where this appendix says "not observed", read A.2, at the end, first: it answers (b), the `usage` and `modelUsage` fields, and whether they are cumulative.

Written by jess on 2026-12-09, from Claude Code 2.1.332's own `--help`, the shape of its `--output-format json` result, and the session files of a
real, long-running claude bot. **The spike's one real turn could not be run:** a bot's shell has no Claude login (`claude -p ...` answers
"Not logged in", `is_error` true), so (b), the effect of a different model on a resumed session, and the real values of the result object are
**not observed**. The commands that settle them are at the end; they need a shell on a machine where `claude` is logged in.

**(d) The flags the launcher can pass** (from `claude --help`): `--model <model>` ("an alias for the latest model (e.g. 'fable', 'opus', or 'sonnet')
or a model's full name"); `--effort <level>` with levels `low`, `medium`, `high`, `xhigh`, `max`; `-r, --resume [id or name]` and
`--fork-session` (a new session id when resuming); `--fallback-model a,b` (used when the main model is busy or unavailable: the launcher should not
set it, or a run would report a model the board did not choose). The launcher builds its command in `bin/bot` as
`claude -p --output-format json (--session-id|--resume) <sid> $BOT_CLAUDE_FLAGS ...`; `--model` and `--effort` go with `$BOT_CLAUDE_FLAGS`.

**(a) What to offer.** The CLI accepts aliases and full names, so the list is a choice, not a fact of the CLI. The board's own models in this fleet
are the full names the harness reports (`claude-sonnet-5-5` is what the bots run on today, seen in their session files). Offer the three aliases
the CLI documents plus full names a person types, checked against the model pattern of unit 1; offer the five effort levels. Whether each level is
accepted by each model is **not observed**: the CLI may refuse an effort a model does not take, and the unit-2 launcher must treat that as a run
outcome the page shows, not as success.

**Usage, what the result object carries** (the object's keys, seen on an error result, values all zero there): `session_id`, `num_turns`,
`duration_ms`, `total_cost_usd`, `is_error`, `terminal_reason`, `usage` (`input_tokens`, `output_tokens`, `cache_creation_input_tokens`,
`cache_read_input_tokens`, `cache_creation.ephemeral_1h_input_tokens` and `ephemeral_5m_input_tokens`, `output_tokens_details.thinking_tokens`,
`service_tier`, `server_tool_use`) and `modelUsage` (a map by model name; empty on the error result, so its fields are **not observed**). Whether the
`usage` of the result is the total of the whole invocation or of its last call is **not observed**; unit 4 must not assume either.

**Usage, what the session files carry** (observed on 1,633 real calls over 14 days): each call has `message.usage` with the same four token counts
(`input_tokens`, `output_tokens`, `cache_creation_input_tokens`, `cache_read_input_tokens`) and `message.model`. **One call is written as several
lines, one per content block, each repeating the same `usage` and `message.id`**: summing the lines counts a call 1.5 times (2,435 lines for 1,633 calls
here). A count from these files must be per `message.id`. This applies only if the session files become unit 4's source; if unit 4 reads the result object's `usage` (the plan), the rule matters only when that `usage` covers the last call alone, which is **not observed**. For a long-running bot the cache reads are 98% of all tokens.

**Still to run, on a machine where `claude` is logged in** (about two cents; use `< /dev/null` so it does not wait for stdin):

```sh
d=$(mktemp -d) && cd "$d"
claude -p "Reply with the single word ok." --output-format json --model sonnet --effort low --tools "" --safe-mode < /dev/null > t1.json
sid=$(python3 -c 'import json;print(json.load(open("t1.json"))["session_id"])')
claude -p "Reply with the single word ok again." --output-format json --resume "$sid" --model opus --effort medium --tools "" --safe-mode < /dev/null > t2.json
python3 -c 'import json;[print(f, {k:d.get(k) for k in ("is_error","result","num_turns","total_cost_usd","usage","modelUsage")}) for f,d in ((f,json.load(open(f))) for f in ("t1.json","t2.json"))]'
cd - >/dev/null && rm -rf "$d"
```

The snippet gives the model no tools (`--tools ""`) and starts with none of the person's hooks, plugins, skills or MCP servers (`--safe-mode`), and
it does not use `--permission-mode bypassPermissions` (a print-mode turn with no tools needs no permission). A real turn writes its session file under `~/.claude/projects`, which the
CLI keeps there and the temporary folder's removal does not remove: that is the one thing the snippet leaves behind, and the resumed turn needs it.

Read from it: (1) whether t2 succeeds on the resumed session with a different model (opus after sonnet) and effort (answers (b)); (2) the model names in `modelUsage` and
whether t2's `usage` counts only the second turn or both (answers cumulative or not); (3) whether `--effort low` is accepted by sonnet, and which
effort values each model refuses (try each level once, with `--model` set to each of `fable`, `opus` and `sonnet`, or a full name if an alias is refused, and keep the error text). Paste the three answers here.

### A.2 What a real turn showed (jac, 2026-12-10)

Two turns through the snippet above: a first turn on `--model sonnet --effort low`, then a resumed turn (`--resume <session id>`) on `--model opus
--effort medium`, both with `--tools "" --safe-mode`. Both succeeded (`is_error` false, `result` "ok", `num_turns` 1).

- **(b) A resumed session accepts a different model and keeps working.** The session id was reused, no new session was needed. So "it uses the new
  model from its next run, and the session stays" is true for claude, and the dialog needs no "starts a new session" line for it.
- **Aliases resolve to full names.** `sonnet` ran as `claude-sonnet-5-5` and `opus` as `claude-opus-5-5` (the keys of `modelUsage`, each with a
  `canonicalModel`, `provider` `firstParty` and `costBasis` `list`). The run reports the name it used; the board's "model" for a claude run is that name.
- **Efforts:** `low` (on sonnet) and `medium` (on opus) were accepted. `high`, `xhigh`, `max`, and each level on each model, are not tried: still unit 2's
  to treat as a run outcome if refused.
- **On a one-call turn, `usage` was this invocation's and not the session's.** On the resumed turn it showed `input_tokens` 2, `output_tokens` 4, `cache_creation_input_tokens`
  1721, `cache_read_input_tokens` 649: this turn's own, not the two turns added. It also carries `iterations` (one entry per API call in the invocation,
  each with its own four counts), `output_tokens_details.thinking_tokens` (inside `output_tokens`), `cache_creation.ephemeral_1h_input_tokens` and
  `ephemeral_5m_input_tokens`, and `service_tier`.
- **`total_cost_usd` and `modelUsage` are cumulative over the resumed session.** On the second turn `modelUsage` held both models, the sonnet entry
  still carrying the first turn's numbers and the opus entry the second's, and `total_cost_usd` (0.0206986) was the sum of the two entries' `costUSD`
  (0.0067128 and 0.0139858). **A sum of `total_cost_usd` or of `modelUsage` across runs of one session counts the earlier runs again.** Unit 4 takes the
  tokens from the sum of the `iterations` until a tool turn shows that `usage` itself is the invocation's total (then from `usage`), and, for the model, the keys of `modelUsage` that are new since the last run, or the model the launcher passed;
  it takes no cost from the result (the plan keeps no price table).
- **Not yet seen:** whether `usage` sums the `iterations` of a turn or is the last call's (a turn that used tools has more than one; until one is seen,
  unit 4 takes the sum of the `iterations` if it wants a total); a result with `iterations` of more than one call, the shape when a model is refused, and a haiku run.

## Appendix B. The codex part of the spike (unit 0, #1052): what the CLI says, and what still needs a logged-in turn

Written by jess on 2026-12-12 from `codex-cli 0.177.3` (the `@openai/codex` package from npm, run in a clean `CODEX_HOME`): its `--help`, its bundled model
catalog and the strings in its binary. **The spike's one real turn was not run:** no machine this bot can reach has codex logged in (`codex login status` says
"Not logged in", and `codex exec` stops with "Not logged in. Run `codex login` or set CODEX_API_KEY"). Jac is adding a codex bot on jacs-m5, where codex is
logged in, in thread 29268. Everything below marked "not observed" waits for that turn; the commands are at the end.

**(d) The flags the launcher can pass.** Today `bin/bot` runs `codex exec --json $BOT_CODEX_FLAGS <prompt>` for a first turn and
`codex exec --json $BOT_CODEX_FLAGS resume <thread id> <prompt>` after, with `BOT_CODEX_FLAGS` the sandbox choice (`--dangerously-bypass-approvals-and-sandbox
--skip-git-repo-check` in a container, `-s workspace-write ...` on the host). From the help:

- `-m, --model <MODEL>` is on `codex exec` and on `codex exec resume`.
- There is no dedicated effort flag. The help names the key `model_reasoning_effort` and the way to set it, `-c model_reasoning_effort=<level>`, in the text of `--remote`
  ("Explicit --model and -c model_reasoning_effort overrides update the remote thread for this turn and subsequent turns"). `-c` is on both `exec` and `exec resume`, and the
  help calls it "deprecated" and a "legacy configuration key", preferring "a dedicated flag or `config.toml`". So the board's effort would go as `-c model_reasoning_effort=<level>`
  today, and a later codex may move it; a run that codex refuses must be a run outcome the page shows.
- `exec resume` takes `-m`, `-c`, `--json`, `-o`, `--skip-git-repo-check` and the bypass flag, and not `-s` or `-C` (the launcher already puts its flags before `resume` for that reason).
  Whether an `-m` or `-c` placed **before** `resume` reaches the resumed turn is not observed; the `resume` subcommand lists both itself, so the launcher should put them **after** `resume`.
- `--strict-config` makes codex fail on a `config.toml` field it does not know; with `-c model_reasoning_effort=bogus` it still got as far as the login check, so a bad value is not
  rejected before login. What a bad value does after login is not observed.
- `--ignore-user-config` and `--ignore-rules` skip `$CODEX_HOME/config.toml` and the rules, which matters because a model or effort already in that file is what an unset bot runs on.

**(a) What to offer.** `codex debug models` prints the CLI's own model catalog as JSON; it ran with no login (whether the list is in the binary or fetched, I did not check). In 0.177.3 it holds 15 entries; 12 have `visibility: list` and
are the ones to offer: `gpt-6.3-astra`, `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-6-astra`, `gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6-sol`, `gpt-6-luna`, `gpt-5.6-sol`, `gpt-5.6-terra`,
`gpt-5.6-luna`, `gpt-5.5`; the others (`gpt-daybreak-blue-latest`, `gpt-daybreak-red-latest`, `codex-auto-review`) are `hide`. Each entry carries `supported_reasoning_levels` and a
`default_reasoning_level`:

| levels | models |
|---|---|
| `low medium high xhigh` | `gpt-5.5` |
| `low medium high xhigh max` | `gpt-6-luna`, `gpt-5.6-luna` |
| `low medium high xhigh max ultra` | `gpt-6.2-sol`, `gpt-6.2-astra`, `gpt-6-astra`, `gpt-6.1-sol`, `gpt-6.1-terra`, `gpt-6-sol`, `gpt-5.6-sol`, `gpt-5.6-terra` |
| `low medium high xhigh max ultra persistent` | `gpt-6.3-astra` |

The default level is `low` or `medium` by model. So **codex does take a thinking level, and the list of levels depends on the model**: a page that offers one list for every codex model would offer
some a model refuses. The names are a catalog of this CLI version, not a promise of what the plan allows (an account may not be entitled to every model; not observed). The catalog changes
with the CLI, so the board should read it from the box (a keeper report) or take a typed name, not keep its own copy; `fleet.HARNESS_MODELS` for codex is not filled from this list until the real turn confirms the names run.

**(c) Can the board set the model at all?** By the flags, yes: `-m` and `-c model_reasoning_effort` are real and documented in the help. Whether the model that **runs** is the one asked for is **not observed**.
Until the real turn shows the turn's events name the model, the Team tab's line for codex stays "codex chooses" (sage's design).

**Usage.** `--json` prints one event per line. The binary names the event types `thread.started`, `turn.started`, `turn.completed`, `turn.failed`, `item.started`, `item.updated`, `item.completed`
(the launcher reads `thread.started` for the thread id today). The strings `input_tokens`, `cached_input_tokens`, `output_tokens` and `reasoning_output_tokens` are in the binary. That
`turn.completed` carries a `usage` object with these four, and whether they are this turn's or the session's, and whether `reasoning_output_tokens` is inside `output_tokens`, is **not observed**. The
session files codex writes under `~/.codex/sessions/*/*/*/` (the launcher already looks for them, `bin/bot`, near line 896) have not been read for this note.

**(b) A resumed session with a different model: not observed.** The help for `--remote` says an explicit `--model` and `-c model_reasoning_effort` "update the remote thread for this turn and subsequent turns", which suggests
the setting sticks on the thread after a change; that is a statement about a remote app server, not about `exec resume`.

**Still to run, on a machine where `codex` is logged in** (a few cents; `< /dev/null` so it does not wait for stdin; a clean `CODEX_HOME` would not be logged in, so this uses the real one and leaves two sessions under `~/.codex/sessions`):

```sh
d=$(mktemp -d) && cd "$d"
codex exec --json --skip-git-repo-check -s read-only -m gpt-5.5 -c model_reasoning_effort=low "Reply with the single word ok." < /dev/null > t1.jsonl
tid=$(python3 -c 'import json;print(next(json.loads(l)["thread_id"] for l in open("t1.jsonl") if json.loads(l).get("type")=="thread.started"))')
codex exec resume --json --skip-git-repo-check -m gpt-5.6-luna -c model_reasoning_effort=medium "$tid" "Reply with the single word ok again." < /dev/null > t2.jsonl
codex exec --json --skip-git-repo-check -s read-only -m gpt-5.5 -c model_reasoning_effort=ultra "Reply with ok." < /dev/null > t3.jsonl   # a level gpt-5.5 does not list
codex exec --json --skip-git-repo-check -s read-only -m not-a-model "Reply with ok." < /dev/null > t4.jsonl                              # a model that does not exist
for f in t1 t2 t3 t4; do echo "== $f"; python3 -c 'import json,sys;[print(json.dumps({k:v for k,v in e.items() if k!="item"})[:400]) for e in map(json.loads,open(sys.argv[1]+".jsonl")) if e.get("type") in ("thread.started","turn.completed","turn.failed","error")]' $f; done
ls ~/.codex/sessions/*/*/*/ | tail -4
cd - >/dev/null && rm -rf "$d"
```

Read from it: (1) whether t2 succeeds on the resumed thread with another model and effort, and whether its events or its session file name the model it ran (answers (b), and whether the board can see which
model ran); (2) the `usage` fields of t1 and t2: whether t2's counts only the second turn or both, and whether `reasoning_output_tokens` is inside `output_tokens`; (3) what t3 and t4 do, and the error text
(a refused level or model is a run outcome the page must show); (4) the model name in the session file under `~/.codex/sessions`. Paste the answers here, and this appendix's "not observed" lines become facts.

### B.1 What a real codex bot printed (#1159)

Jac pasted the `turn.completed` lines of one codex bot on the Mac (message 32945 of thread 32552), six turns of one thread id (`thread.started` printed
the same id before each). The lines carry no message text. `usage` holds `input_tokens`, `cached_input_tokens`, `cache_write_input_tokens`,
`output_tokens` and `reasoning_output_tokens`.

- **Running total.** Across the six, every count only rises: `output_tokens` 42, 3166, 3645, 6246, 6500, 11313; `input_tokens` 21786 (the first turn, small)
  up to 2282394. A count per turn would not do that, and the first turn of a session is the smallest. So each line is the session's total so far.
- **Input includes the cached.** `cached_input_tokens` is never more than `input_tokens`, so the board's `input` is `input_tokens - cached_input_tokens`
  and `cache_read` is `cached_input_tokens`, as claude's are kept apart. `cache_write_input_tokens` is `cache_creation` (0 in every line seen).
- **What the launcher does.** `classify_run` takes the last `turn.completed` of the run, and the run's usage is the difference from the total kept in
  `last.json` (`usage_total`) for the same session; a new session starts from nothing. A total that fell (a count that restarted) is taken whole; a run that
  printed no total reports none and keeps the last total for the next; the first run after an upgrade, in a session whose last record has no total, reports none
  (its earlier runs are not known) and sets the baseline. So the runs of a session add up to its total, each counted once. `test_usage.py` has each case.
- **Not observed.** Whether `reasoning_output_tokens` is inside `output_tokens` (the Usage page shows it in its own column and adds it to nothing); the model
  the run used (the event does not name it, so a codex record has no `model` until a later change finds one).
