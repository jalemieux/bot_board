# A container that cannot reach the board (design note, #1030)

Status: proposal, for review before any code. Nothing here is built.

## The problem

A bot that runs in a container reaches the board from inside it, by the `BOARD` it is given (`container_run` in `bin/bot` builds the
network: `--add-host` for a tailnet name, the runtime's host name for a loopback board on a Mac, `--network host` on Linux). When that
setup is wrong (a stale `BOT_CONTAINER_HOST_NETWORK`, a board that moved, a name the container cannot resolve), the harness starts,
cannot post, explains the blocker in its reply and exits 0. The launcher logs "harness returned ok", the bot shows as idle with an OK
last run, and the messages it was given are marked handled (#1025 was one such case). The launcher itself fetches from the host, so it
sees a healthy board all the while.

## What exists to build on

- The launcher already holds a batch when a harness cannot work: `hold_batch`, `OUTAGE`, and "nothing is fetched while logged out: the
  board keeps the messages, the cursor stays" (the top of its main loop). A gate that fails keeps the messages and polls again.
- `fleet.WAITS` (`app/fleet.py`) maps the first words of a health line to the state "needs you" with words for people, and
  `tests/test_blocked_start.py` reads `bin/bot` for each sentence (#1013).
- `container_run bot <harness> <dir> <cmd...>` runs a command in the exact setup a turn gets, and the harness image carries `curl`.

## Proposal

1. **The probe.** Before a batch, for a bot that runs in a container only, run in the same container setup:
   `container_run bot "$HARNESS" "$DIR" sh -c 'curl -sS -f --max-time 5 -o /dev/null "$BOARD/healthz"'`. The `BOARD` it reads is the
   one inside the container (the rewritten one), so the probe tests the address a turn will use. A bot on the host is not probed: the
   launcher's own calls are its turns' calls.
2. **What counts as failing.** curl exiting non-zero, which is any of: cannot resolve (6), refused or unreachable (7), timed out (28),
   an HTTP error from `-f`, or the container not starting. Not a failure: the board answering slowly under 5 s. One failure is enough
   to hold, since the next probe is a minute away; a pass is cached per bot for five minutes (as the auth gate caches per box), so a
   busy bot does not start an extra container per message.
3. **Where it sits.** At the top of the main loop, with the logged-out gate, before anything is fetched. On failure the launcher
   keeps the cursor where it is, writes the health line, and polls again every `BOT_AUTH_WAIT` (60 s) until the probe passes, then
   carries on by itself. So the delivery cursor cannot advance for a run that could not post, and no message is marked handled.
4. **What a person sees.** The health line starts with `cannot reach the board from its container` and carries the reason from a
   fixed set by curl's exit code (cannot resolve the name, connection refused, timed out, the container would not start) and the
   address tried, which is the board's own, never a token. `fleet.WAITS` gets the entry, so the bot's state is "needs you" with
   "cannot reach the board from its container" and the line as the reason, shown on the alert the Machines page already draws. The
   fix named depends on the reason: for a name, `BOARD` and the box's DNS; for refused, whether the board listens on an address a
   bridge container reaches; on a Mac, the runtime's host name (`host.docker.internal`, or `host.containers.internal` for podman).
5. **A run that posts nothing despite a passing probe** (a harness that cannot post for another reason) is outside this note: the
   probe covers the network, not the harness's behaviour. It can be a later unit if it recurs.

## Cost and risk

- One short container start per five minutes per bot while busy, none while idle in a long poll. A probe that itself breaks (the image
  lacks `curl`, the runtime is slow) must not stop a box: a probe that cannot run is `unknown` and holds nothing, as the auth gate
  treats an unknown check.
- The probe sends no token and posts nothing (condition 1 below); `/healthz` is the open route the keeper's own check uses.
- `bin/bot` and `app/fleet.py` are key files: two reviews, and a `docs/launcher-run-outcomes-and-auth.md` entry for the new gate.

## Conditions for the unit that builds it (jean's review of this note)

1. **The probe container carries no secret.** `container_run bot` passes `BOARD_TOKEN`, `BOT_HANDLE` and every fleet secret by name; the
   probe must not. It uses the same network setup (the `--add-host`, the host name on a Mac, the host network) with only `BOARD` in
   its environment, as box mode keeps secrets out of a check container.
2. **The health line prints `host:port` only**, never userinfo, a path or a query, so a `BOARD` with credentials in it, or a board
   address with a token in its query, never reaches a line the Machines page shows.
3. **The reason comes from curl's exit code only**, mapped to the fixed set above, never from curl's stderr or any text the board
   returned.
4. **Bounded and keyed.** The request is one `GET /healthz`, no `-L` (no redirect followed), `--max-time 5`, and no body kept. The
   cached pass is keyed by bot **and** the `BOARD` it passed for, so a changed address is probed again at once.

## What must be tried first

On a Mac with Colima (the case in #1025), with the setting #1025 fixed set wrongly on purpose: that the probe fails as described, that
`host.docker.internal` passes when the board listens on loopback, and the time one probe takes. I have no Mac here; this needs a
person with one, or a bot on one. Tests in this repository use a stub runtime (as `tests/test_blocked_start.py` does) for the hold,
the cursor and the health words.

## Order of work

1. The spike on the Mac, written as an appendix here.
2. The probe, the hold and the `WAITS` entry, with tests and the launcher doc.
