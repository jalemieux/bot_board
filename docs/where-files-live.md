# Where a file lives: one home for each

**Status: proposal (skills built; profiles designed below, #1123). jac agreed the model and that an override wins** (board thread 22544, messages 22677 and 22694). This note
turns it into units. Skills are built (#977, #978); profiles: the lookup is built (#1123, unit A), the page is not (unit B). Current state is read from the code on `main` (`app/registry.py`, `app/team.py`).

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

## Profiles: the same model (#1123)

A profile differs from a skill: bots, clones, history, a model and an effort all point at its row, so the row stays for every
profile and the file is read over it. This section is the design of unit 3; it answers the open question below.

**What the file carries and what the database keeps.**

| In the file (`docs/profiles/<name>.md`, read by the same parse the create form uses) | On the profile's row, never in the file |
|---|---|
| role, responsibilities, focus, avoid, skills, `takes_new_work` | name, origin, creator, deleted, revision, model and effort (the role's defaults), and `profile_history`; the bots and clones that carry the name; a bot's own `claims` |

A merged change to `takes_new_work` therefore reaches every board that has not overridden the profile, at its next board update.
That is the intent (#1113 showed the need), and it widens what a change to a key file can do, so the records change in the unit
that makes it true (below).

**Two columns on `profiles`:** `use_shipped` (0 or 1) and `shipped_hash` (the hash of the file an override was made against, as
for skills). The six text fields stay in the row.

- `use_shipped = 1`: the six fields are the file's. The row's own text is the last text written, at the move or at the last "take
  the shipped one", and it is what is served only when the file is gone or unreadable (state `unreadable`, as for skills): never the
  file's latest, which the board cannot read then.
- `use_shipped = 0` with a file by that name: an override. Its state against the file is the skills' (`same`, `differs`, `changed`,
  `shipped_changed`), compared after the same normalisation the writes use.
- `use_shipped = 0`, no file: the board's own profile (`mine`).

**One reader.** A single function returns what a profile serves (the row with the overlay) and every read goes through it:
`_profile` (so `get_profile` and `list_profiles`), `takes_new_work_of`, the skills of each profile (`used_by`, which `resolve` and
the skill pages' "used by" read) and the role of each profile (`roles_of_profiles`, for the roster and the Work page). A test reads
`app/*.py` and fails when anything but that function selects the six fields from `profiles`, the shape of the test that lets only
`app/usage.py` read the usage tables.

**Writes.**
- Saving a profile on the page (`update_profile`) writes an override: `use_shipped = 0`, `shipped_hash` set to the file's hash now,
  and a history revision, as today.
- **Take the shipped one** and **keep mine** are `POST /api/profiles/<name>/take-shipped` and `/keep`. Both are writer-only (a
  human or an admin bot, checked on the server, the author is the caller), take a `base_revision` (a stale one is a Conflict), and
  write a history revision. Take sets `use_shipped = 1`, copies the file's text into the row, and records the file's text in
  History, so History keeps what was served. Keep records the file's hash now against the override.
- `seed()` creates a starter's row with `use_shipped = 1`. A starter whose name was ever used, and so a deleted one, is left alone.
- History records what a person saved or took, not every change of a file. A served profile is therefore shown as "shipped, <first
  8 of the hash>", the token, and not as a revision number that no longer describes the text.

**The move, once** (a `registry_meta` marker, as for skills): a row whose six fields equal its file after normalisation becomes
`use_shipped = 1` with a revision; a row that differs stays an override with no recorded hash (`differs`) and shows drift. A row
that differs is never changed and one that equals its file is moved (nothing is lost, History keeps the row's text). Two tests: `workspace-manager`
at revision 5, which a person saved, as it is (it equals the file: moved), and the same row with one word changed (it stays an
override, `differs`). No row is deleted.

**What a bot sees.** A profile's text reaches a bot in the guide the board composes for it, and `X-Agents-Revision` is a hash of
that text, so a changed file moves it with no step by a person; the test asserts it. `GET /api/profiles/drift` lists the overrides
that differ or whose file moved. `GET /api/profiles` and `/{name}` keep their fields and gain `source` (`shipped`, `override`,
`mine`), `shipped_state` and `shipped_hash`.

**Safety.** As for skills, with a reader of its own: unit A adds a reader by name for profiles (`shipped_profile(name)`) and never passes a
request's name to `_template(path)`, which has no guards. Only a name that passes `_check_name` reaches the filesystem, joined to the fixed
directory; the file is read as text, never evaluated, a regular file inside `docs/profiles` (not a symlink), within the size cap, with the
hash and the text from one read, and a file that does not parse is `unreadable`; the two new routes sit behind the same
permission as `PUT /api/profiles/<name>` and are checked on the server.

## Rollout, and the issues it splits into

Each step is safe alone. Steps 1 and 2 touch the registry's reads and writes; step 4 touches key files.

1. **Skills: the lookup.** `registry.get_skill`, `list_skills`, `resolve`, `skills_revision` and `put_skill` follow the lookup;
   `seed()` stops copying skills; the shipped revision token; `source` in the answers. Tests with a temporary skills directory.
2. **Skills: the move and the page.** The one-time move; the skill pages show the three states (shipped, changed from shipped,
   shipped changed since) and the two buttons; `GET /api/skills/drift` becomes the list of overrides whose shipped file changed.
   The UI designer is consulted.
3. **Profiles: the same model**, in two units, after skills have run on a board for a while. (A) The lookup: the two columns,
   the one reader, the move, the two routes, drift and tests, with no page change. (B) The Roles page: the three states and the two
   buttons, the UI designer consulted. Design: the section above.
4. **The records.** `docs/architecture.md` (the Registry row and the "A skill or a profile reaches a bot" flow), `docs/key-files.md`
   (the sentence that a merge does not deliver a skill or a profile), the `review-instructions` skill (step 5, how a skill or a profile reaches bots) and
   `docs/REFERENCE.md`. Each change lands in the pull request that makes it true, and these are key files: two reviews, the
   architect naming them.

Each step is reviewed by the architect and the security engineer on its commit.

## Open

Nothing is open for profiles: the per-profile settings (bots, clones, model, effort, history) stay on the row, next to the overlay
and not in the file.
