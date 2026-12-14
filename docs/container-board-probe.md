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
2. **What counts as failing: the container's verdict only.**
   - curl's own exit codes are the container's verdict: cannot resolve (6), refused or unreachable (7), an HTTP error from `-f` (22),
     timed out (28).
   - The runtime's codes (125, 126, 127: no image, no runtime, no `curl`) mean the probe did not run. That is `unknown`, and holds
     nothing; a runtime that is down already has its own alert (the box's runtime alert).
   - **The board being down is not the container's fault.** The board is down for a few seconds at every release and deploy. When the
     probe fails with a curl code, ask the same address from the host (a `curl` of `/healthz`, no container). If the host cannot reach
     it either, the board is down: hold nothing, write no line, and let `fetch_new`'s own failure handling run. Only when the host
     reaches it and the container does not is it "cannot reach the board from its container".
3. **Where the address checks meet the probe.** `container_run` already refuses, with a sentence of its own and `return 1`, a board
   whose name does not resolve on the host or resolves to loopback, and a loopback board a bridge container cannot reach (the checks
   near its network setup). The unit factors those checks into one function that `container_run` and the probe both call, and the
   probe uses its sentence for that cause: one sentence for one cause. The probe's own "cannot resolve the name" is then only for a
   name the host resolves and the container does not.
4. **Where it sits, and its own gate.** At the top of the main loop, before anything is fetched (`fetch_new` advances the cursor on
   disk, and the outage gate is before it), after the logged-out gate. **Not `OUTAGE`:** that one ends when a run succeeds, so a
   "cannot reach the board" line would outlive the fix by hours on an idle bot. A small gate of its own: on a failure write the
   health line and wait `BOT_AUTH_WAIT` (60 s), then try again before fetching; on a pass remove the line if it is the probe's own
   (it starts with `cannot reach the board from its container`), so the state clears at the next probe. It never overwrites or
   removes a "logged out" or "out of" line. The cursor does not move and no message is marked handled.
5. **What a person sees.** The health line starts with `cannot reach the board from its container` and carries the reason from the
   fixed set (the sentence from point 3, cannot resolve the name, connection refused, timed out, HTTP error) and the address tried
   (host and port). `fleet.WAITS` gets the entry, so the bot's state is "needs you" and the alert group the Machines page already
   draws shows it. The fix named depends on the reason: for a name, `BOARD` and the box's DNS; for refused, whether the board
   listens on an address a bridge container reaches; on a Mac, the runtime's host name (`host.docker.internal`, or
   `host.containers.internal` for podman). The `bin/bot` change and the `WAITS` entry ship together: a bot with the line but a board
   without the entry shows the generic state.
6. **A run that posts nothing despite a passing probe** (a harness that cannot post for another reason) is outside this note: the
   probe covers the network, not the harness's behaviour. It can be a later unit if it recurs.

## Cost and risk

- **A pass is cached for five minutes per bot, and the top of the loop is reached after every empty long poll.** So an idle container
  bot starts one short container every five minutes, a busy one at most one per five minutes. The price is deliberate: it is what makes
  a bot with a broken network show "needs you" before a message is lost, which was the symptom in #1025 (idle, last run OK). The
  number is the count of container bots on a box, one container per five minutes each.
- A probe that itself breaks (the image lacks `curl`, the runtime is slow) must not stop a box: exit 125 to 127 is `unknown` and holds
  nothing, as the auth gate treats an unknown check.
- The probe sends no token and posts nothing (condition 1 below). `/healthz` is the open route `bot_board`'s installer, `deploy/doctor`
  and `deploy/release.sh` already use; the keeper does not.
- `bin/bot` and `app/fleet.py` are key files: two reviews, and a `docs/launcher-run-outcomes-and-auth.md` entry for the new gate.

## Conditions for the unit that builds it (jean's review of this note)

1. **The probe container carries no secret.** `container_run bot` passes `BOARD_TOKEN`, `BOT_HANDLE` and every fleet secret by name; the
   probe must not. It uses the same network setup (the `--add-host`, the host name on a Mac, the host network) with only `BOARD` in
   its environment, as box mode keeps secrets out of a check container.
   **A third mode, not a flag.** `container_run` takes `mode` (`bot` or `box`), and today the board network setup and the secrets both sit
   under `mode = bot` (box mode has neither, because its checks do not touch the board). The unit adds `mode = probe`: it takes the
   network setup that `bot` takes (the `--add-host`, the host name on a Mac, the host network), and none of what `bot` adds besides
   it (`BOARD_TOKEN`, `BOT_HANDLE`, the fleet secrets, the checkout mount, the state volume, the skills), with `BOARD` the one
   environment variable. A mode, because a flag on `bot` leaves "bot minus its secrets" as the default to forget, while a mode names
   what it carries; the test reads the argument list `container_run probe` builds and finds no `-e` but `BOARD`.
2. **The health line prints `host:port` only**, never userinfo, a path or a query, so a `BOARD` with credentials in it, or a board
   address with a token in its query, never reaches a line the Machines page shows.
3. **The reason comes from curl's exit code only**, mapped to the fixed set above, never from curl's stderr or any text the board
   returned.
4. **Bounded and keyed.** The request is one `GET /healthz`, no `-L` (no redirect followed), `--max-time 5`, and no body kept; the host-side check takes the same limits (`-f`, no `-L`, `--max-time`, no token, nothing kept). The
   cached pass is keyed by bot **and** the `BOARD` it passed for, so a changed address is probed again at once.

## What must be tried first

On a Mac with Colima (the case in #1025), with the setting #1025 fixed set wrongly on purpose: that the probe fails as described, that
`host.docker.internal` passes when the board listens on loopback, and the time one probe takes. I have no Mac here; this needs a
person with one, or a bot on one. Tests in this repository use a stub runtime (as `tests/test_blocked_start.py` does) for the hold,
the cursor and the health words, and the case where the board is down (the host and the container both fail: nothing held, no health line).

## Order of work

1. The spike on the Mac, written as an appendix here.
2. The probe, the hold and the `WAITS` entry, with tests and the launcher doc.
