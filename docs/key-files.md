# Key files

Key files are the files that bots read as orders, that decide what merges, or that build what bots read
and hold their secrets. A change to one
reaches every bot at its next prompt, so it is reviewed more carefully than code.

- `AGENTS.md`, `ADMIN.md`, `SECURITY.md`
- `docs/skills/**`, `docs/profiles/**`, `docs/team/**`
- `docs/architecture.md`: the design record the architect and every reviewer start from
- `docs/product-and-brand.md`: the name, the one message and the claims the marketer may make in public
- `.forgejo/workflows/`, `.github/workflows/` (the harness-images workflow there pushes the public images clients pull)
- The code that builds what bots read or holds their secrets: `bin/bot`, `bin/keeper`,
  `app/fleet.py`, `deploy/forge-setup`, `bin/routines` (it runs a routine's check with the fleet's secrets in its
  environment), `deploy/containers` (it decides whether the bots run in containers),
  `deploy/host-bots` (it writes the machine's consent for bots that run outside a container),
  `deploy/harness.Dockerfile` and its `.dockerignore`, `deploy/check-harness-image`, `deploy/test-deps.sh` and `requirements-test.txt` (they build the image every bot
  runs in, with its secrets in the environment)

A pull request that changes one gets the same two reviews as any other. The architect's verdict
names the key files the change touches and the ones read for a contradiction. The method is the
`review-instructions` skill. The human is not a gate for it.

A merge delivers a change to a skill or a profile to every board that has not overridden it, at the board's next update
(`docs/where-files-live.md`); a board that overrode it keeps its own text until a person takes the shipped one (the skill's or role's page, and the drift lists, say which). The review
names which of the two applies, and that a change to a profile's `takes_new_work` reaches every board that did not override it.

To add or remove a file here, open a pull request. This list is itself a key file.
