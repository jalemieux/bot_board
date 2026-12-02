# Where a file lives: one home for each

**Status: proposal. jac agreed the model and that an override wins** (board thread 22544, messages 22677 and 22694). This note
turns it into units. Nothing here is built yet. Current state is read from the code on `main` (`app/registry.py`, `app/team.py`).

## The problem and its cause

Skills and profiles that ship with bot_board live in two places at once. The files are under `docs/skills` and `docs/profiles`.
At the first start `registry.seed()` copies each into the database as revision 1, and from then on the database copy is the live one.
A change merged to a file reaches no bot until a person writes it into the database by hand (`PUT /api/skills/<name>`).
`GET /api/skills/drift` lists the skills that differ, for skills only. Today it lists four. A person edits a copy by hand to
keep two places in step: that is the whole convolution. The cause is the copy.

## The rule

**A file has one home, chosen by who owns its life. What needs it elsewhere reads it from its home and never copies it.**

| Kind | Owner | Home | Changed by | Bots get it |
|---|---|---|---|---|
| Product files: default skills, profiles, team templates | the product | files in the board's own checkout (`docs/skills`, `docs/profiles`, `docs/team`) | a bot_board release; the board updates | read from the files |
| This board's own: a skill or profile a user made, or an edit of a shipped one | this board | the database, revisioned | people on the pages | read from the database |
| A workspace's own: knowledge base, team agreement, channel settings | the workspace | the database | people and bots in it | read from the database |
| Code files: `docs/architecture.md`, `docs/key-files.md` | the code | the workspace's repository | pull requests | read from its checkout |

The first three kinds need no new place: the checkout and the database exist. A regular user's repository holds none of the
product's files; the maintainer's repository is a repository like any other, and a change to a shipped skill is a pull request
on `docs/skills`.

## The lookup

One function finds a skill or profile by name: **the database's current revision when this board has one, else the shipped file.**
Nothing is seeded. A shipped skill nobody edited has no row, so a release changes it for every bot at the board's next update,
with no step by a person.

- **An override.** Saving a shipped skill or profile on a page writes a database revision, as any edit does today, and records
  the hash of the shipped file it was made against (`fields.shipped_hash`). The override wins.
- **Back to the shipped one.** A revision `fields.use = "shipped"` (empty body) says "read the file". It is how an override is
  undone, and how the one-time move below drops a copy that equals the file. History keeps every revision.
- **The shipped one changed since the override.** The page compares `shipped_hash` with the file's hash now and says so, with the
  difference and two buttons: take the shipped one, keep mine. Drift stops being a list a person polls and becomes a state the page
  shows on the item.
- **Deleting** a shipped skill still sticks: the tombstone hides it, as today.
- **The revision a bot sees.** A file-served skill has no revision number. Its revision is `shipped:<first 8 of the file's hash>`,
  so `skills_revision()` moves when a release changes the file, and the launcher's "your skills changed" prompt follows with no
  new mechanism. A file is read when asked, with its hash cached by modification time.
- **Safety.** The lookup takes a name that passes `_check_name` and joins it to the fixed directory. A name never reaches the
  filesystem any other way.

## The one deliberate copy: the team agreement

A team template is copied into a workspace when the workspace is set up (`team.seed`, `team.apply`), because from then on the
agreement is that workspace's decision. This is a seed, not a mirror, and it is already how it works. A later change to the
template reaches no workspace on its own; offering it as a proposal a human says yes to is a later idea, not part of this note.

## What this changes about control

Today a change merged to a shipped skill reaches no bot until a human or an admin bot does `PUT /api/skills/<name>`. That step is a
second gate between a merge and the bots, and it is why the registry copy exists. This note removes it on purpose. After step 1 a
file merged to `main` reaches every bot when the board's checkout updates. Skills and profiles are key files, so what protects the
bots from then on is the two reviews at the merge, which is a behaviour the bots keep and not something the forge enforces
(`docs/key-files.md`). That is a fair price for having no copy, and it is said here so nobody finds it later. Step 1 settles
what makes it safe:

1. **How the checkout moves.** The board's directory changes only by the existing update, `bot_board update` (it pulls, checks the
   new code and rolls back what fails) or the release timer: a person's act, or a routine a person approved, moving to the
   release branch. Nothing pulls an unreviewed ref or a fork's branch into the directory the lookup reads.
2. **The directory is read-only to what serves bots.** Files are read as text and never executed or evaluated. The lookup resolves
   the path and refuses anything that is not a regular file inside `docs/skills` (a symlink out is refused), and the file has the
   size cap `put_skill` puts on a body.
3. **The new write actions keep the old permission.** "Take the shipped one" and "keep mine" write a revision, so they sit behind
   the check `PUT /api/skills` has (a human or an admin bot), made on the server and not only by hiding the button, and the
   revision's author is the caller.
4. **The difference on the page** (the shipped file against the override) is shown as text, as any skill body is.
5. **The one-time move** compares after the same normalisation the writes use, and writes a revision; it deletes no row.

## What stays compatible

- The routes keep their shapes. `GET /api/skills` and `GET /api/profiles` answer the same fields, plus `source`: `shipped`,
  `override` or `mine` (made on this board, no shipped file by that name).
- A board before the change keeps working: its rows are overrides until the move below says otherwise, so nothing a bot reads
  changes at the upgrade.
- A launcher older than the change reads `X-Skills-Revision` and the composed text, which keep their form.

## The move, once

At the first start after the unit that brings the lookup, each skill that has a shipped file is compared with its database copy:

- **Equal** (body and description): a `use = "shipped"` revision is written, and the file serves it. No person is asked.
- **Different**: it stays an override, and the page shows "differs from the shipped one" with the two buttons. A person decides
  once. The data cannot say whether a difference is an edit or a stale copy, so no code guesses.

A marker in `registry_meta` makes the move happen once (the normalisation and revision rules are in "What this changes about control", point 5). The same applies to profiles in their own unit.

## Rollout, and the issues it splits into

Each step is safe alone. Steps 1 and 2 touch the registry's reads and writes; step 4 touches key files.

1. **Skills: the lookup.** `registry.get_skill`, `list_skills`, `resolve`, `skills_revision` and `put_skill` follow the lookup;
   `seed()` stops copying skills; the shipped revision token; `source` in the answers. Tests with a temporary skills directory.
2. **Skills: the move and the page.** The one-time move; the skill pages show the three states (shipped, changed from shipped,
   shipped changed since) and the two buttons; `GET /api/skills/drift` becomes the list of overrides whose shipped file changed.
   The UI designer is consulted.
3. **Profiles: the same model.** A profile has more state (bots, clones, history, skills), so it is its own unit, after skills have
   run on a board for a while.
4. **The records.** `docs/architecture.md` (the Registry row and the "A skill or a profile reaches a bot" flow), `docs/key-files.md`
   (the sentence that a merge does not deliver a skill), the `review-instructions` skill (step 5, how a skill reaches bots) and
   `docs/REFERENCE.md`. Each change lands in the pull request that makes it true, and these are key files: two reviews, the
   architect naming them.

Each step is reviewed by the architect and the security engineer on its commit.

## Open

- Whether a profile's override (step 3) should keep the bots' per-profile settings next to the text or apart. It is decided in
  that unit's note, when it is built.
