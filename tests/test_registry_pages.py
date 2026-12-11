"""Skills and Profiles on /fleet, and the pages under /fleet/skills/ and /fleet/profiles/.
Run with python -m unittest discover -s tests."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from html.parser import HTMLParser
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fastapi.testclient import TestClient
from app import db, main, registry_web
import regpages
from test_skills_shell import run as draw_skills      # the Skills page's script run under node (#874)

VOID = {"br", "img", "input", "meta", "link", "hr", "col", "wbr", "source"}


class Balance(HTMLParser):
    """Every opened tag is closed, in order: the pages are hand-built strings."""
    def __init__(self, page):
        super().__init__()
        self.stack, self.errors = [], []
        self.feed(page)
        if self.stack:
            self.errors.append("unclosed: " + ", ".join(self.stack))

    def handle_starttag(self, tag, attrs):
        if tag not in VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.errors.append(f"</{tag}> closes {self.stack[-1] if self.stack else 'nothing'}")
        else:
            self.stack.pop()


class RegistryPages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        self.client = TestClient(main.app, base_url="http://fleet.example:8080")
        self.client.__enter__()
        self.human = self.register("op", "human")
        self.keeper = self.register("keeper-box", "keeper")
        self.client.post("/api/workspaces", headers=self.human, json={"slug": "proj", "name": "Proj", "purpose": "x"})
        self.client.put("/api/fleet/hosts/box", headers=self.keeper, json={"bots": [
            {"handle": "wren", "harness": "claude", "status": "waiting", "serves": "/pool", "pool": True}]}).raise_for_status()
        r = self.client.put("/api/fleet/bots/jane", headers=self.human,
                            json={"host": "box", "run": True, "harness": "claude", "workspace": "proj", "profile": "developer"})
        self.assertEqual(r.status_code, 200, r.text)
        self.client.put("/api/skills/release-notes", headers=self.human, json={
            "body": "---\nname: release-notes\ndescription: Notes <for> a tag.\n---\n\n## Steps\n\n1. List `gh pr list` output.\n"
                    "2. Group by **area**.\n\n```\nexample\n```\n", "base_revision": 0, "reason": "first"}).raise_for_status()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, "conn"):
            db._local.conn.close()
        self.tmp.cleanup()

    def register(self, handle, kind, workspace=None):
        r = self.client.post("/api/agents", json={"handle": handle, "kind": kind, "workspace": workspace})
        self.assertEqual(r.status_code, 201, r.text)
        return {"Authorization": "Bearer " + r.json()["token"]}

    def balanced(self, page):
        errors = Balance(page).errors
        self.assertEqual(errors, [], errors[:5])

    def test_fleet_page_keeps_each_section_on_its_tab(self):
        # the seeds name no forge (#394): mark one lifecycle skill mandatory on the developer profile for the star
        p = self.client.get("/api/profiles/developer").json()["profile"]
        self.client.put("/api/profiles/developer", headers=self.human, json={
            **{k: p[k] for k in ("role", "responsibilities", "focus", "avoid")}, "base_revision": 1,
            "skills": [{"name": "github-lifecycle", "mandatory": True}, {"name": "forgejo-lifecycle"}], "reason": "for the test"}).raise_for_status()
        page = self.client.get("/machines").text
        self.balanced(page)
        for first, then in (("tab-machines", "fleet-machines"),
                            ("fleet-machines", "versions-slot"), ("versions-slot", "tab-settings"), ("tab-settings", "secrets")):
            self.assertLess(page.index(f'id="{first}"'), page.index(f'id="{then}"'))
        # skills: the list is /skills's, drawn by its script (tests/test_skills_shell.py); the Machines page holds no skills pane (#943)
        for gone in ('id="tab-skills"', 'id="fleet-skills"', 'href="/fleet/skills/github-lifecycle"'):
            self.assertNotIn(gone, page)
        skills = self.client.get("/skills").text
        self.assertIn("+ Add a skill", skills)
        # one form (board thread 8119): a GitHub link, or the skill written there
        self.assertIn('id="skill-add"', skills)
        self.assertNotIn('name="source"', skills)       # #328: no GitHub form; the skill is written here
        self.assertIn('name="body"', skills)
        # roles: an empty shell (#873); its table is drawn by the page's script from /api/profiles
        self.assertNotIn('id="fleet-profiles"', page)
        shell = self.client.get("/roles").text
        self.assertIn('id="roles-root"', shell)
        self.assertNotIn("Roles · 12", shell)
        page = regpages.roles_html(self.client)
        self.balanced(page)
        # profiles: the six seeded, their skills with ★ for mandatory, the bots, the actions
        self.assertIn("Roles · 14", page)
        self.assertIn('href="/fleet/profiles/new"', page)
        self.assertIn('href="/fleet/profiles/new?from=developer"', page)
        self.assertIn('<span class="star" title="mandatory">★</span>', page)
        self.assertIn('1 · <a href="/a/jane">jane</a>', page)
        self.assertIn("0 · no bot yet", page)
        self.assertNotIn('class="act del-profile" data-name="developer"', page)     # jane carries it
        self.assertIn('class="act del-profile" data-name="artist"', page)
        # no edit control anywhere for a profile
        self.assertNotIn("edit profile", page.lower())
        # bots without a profile are gathered on the last row
        self.assertIn('id="profile-none"', page)
        self.assertIn('<a href="/a/wren">wren</a>', page)

    def test_roles_are_grouped_core_first_and_a_clone_of_a_shipped_role_is_core(self):
        """#953: Core roles (a shipped template, or made from one) first, the rest under Specialized and custom roles; each folds."""
        for name, origin in (("developer-4", "developer"), ("mesh-designer", "")):
            p = self.client.get("/api/profiles/developer").json()["profile"]
            r = self.client.post("/api/profiles", headers=self.human, json={
                "name": name, **{k: p[k] for k in ("role", "responsibilities", "focus", "avoid")}, "skills": [], "from": origin})
            self.assertIn(r.status_code, (200, 201), r.text)
        page = regpages.roles_html(self.client)
        self.balanced(page)
        core, custom = page.index('id="roles-core"'), page.index('id="roles-custom"')
        self.assertLess(core, custom)
        for name, where in (("developer", "core"), ("developer-4", "core"), ("artist", "core"), ("mesh-designer", "custom")):
            at = page.index(f'id="profile-{name}"')
            self.assertEqual(core < at < custom, where == "core", name)
        self.assertIn("Core roles", page)
        self.assertIn("Specialized and custom roles", page)
        self.assertRegex(page, r'id="roles-core" open><summary><h2>Core roles</h2> <span class="dim">\d+ roles? · \d+ bots?</span>')
        flat = regpages._run(registry_web.ROLES_JS, "(() => { const D = composeRoles(JSON.parse(require('fs').readFileSync(0, 'utf8'))); return rolesHtml(D.profiles, D.orphans, null); })()",
                             [self.client.get("/api/profiles").json(), self.client.get("/api/fleet").json(), None])
        self.assertNotIn("role-group", flat, "templates that could not be read: one list, as before")
        self.assertIn('id="profile-developer"', flat)
        none = page.index('id="roles-none"')
        self.assertGreater(none, custom)
        self.assertGreater(page.index('id="profile-none"'), none, "bots with no role come after both groups, under their own heading, in no count")
        self.assertIn("<h3>Bots with no role</h3>", page)
        self.assertIn('from the developer template', page, "a role made from a shipped template says so, with no link to a page it may not have")
        self.assertNotIn('cloned from <a href="/fleet/profiles/developer">', page)

    def test_skill_page_edits_previews_and_lists_history_and_users(self):
        shell = self.client.get("/fleet/skills/release-notes")
        self.assertEqual(shell.status_code, 200)
        self.assertIn('id="reg"', shell.text)                     # an empty shell: the script reads /api
        self.assertNotIn("<h1>release-notes</h1>", shell.text)       # nothing of the skill is in the HTML: the script fills it in
        page = regpages.skill_html(self.client, "release-notes")
        self.balanced(page)
        self.assertIn("<h1>release-notes</h1>", page)
        self.assertIn("Save as rev 2", page)
        self.assertIn('name="reason" required', page)
        self.assertIn("History · 1", page)
        self.assertIn("No profile lists it yet", page)
        self.assertIn('class="act del-skill" data-name="release-notes" data-rev="1">', page)
        self.assertNotIn("data-rev=\"1\" disabled", page)
        # the preview is rendered Markdown, escaped
        self.assertIn("<h4>Steps</h4>", page)
        self.assertIn("<ol>", page)
        self.assertIn("<code>gh pr list</code>", page)
        self.assertIn("<b>area</b>", page)
        self.assertIn("<pre><code>example</code></pre>", page)
        self.assertIn("Notes &lt;for&gt; a tag.", page)
        self.assertNotIn("<for>", page)
        # the seeded skill is used by developer, so its delete is refused on the page too
        page = regpages.skill_html(self.client, "github-lifecycle")
        self.balanced(page)
        self.assertIn("Used by · 3", page)
        self.assertIn('<a class="chip" href="/fleet/profiles/developer">developer</a> <span class="dim">1 bot · @jane', page)
        self.assertIn('data-name="github-lifecycle" data-rev="0" disabled>', page)
        self.assertIn("Refused while 3 profiles list it: architect, developer, workspace-manager.", page)
        self.assertEqual(self.client.get("/api/skills/nope?json").status_code, 404)      # the shell answers 200; the page says so from this
        # history grows and old revisions offer restore
        self.client.put("/api/skills/release-notes", headers=self.human,
                        json={"body": "## Steps\n\nNew.\n", "fields": {"description": "Notes."}, "base_revision": 1,
                              "reason": "shorter"}).raise_for_status()
        page = regpages.skill_html(self.client, "release-notes")
        self.assertIn("History · 2", page)
        self.assertIn('class="act restore needs-me" data-rev="1"', page)
        self.assertNotIn('data-rev="2">restore', page)
        self.assertIn("shorter", page)

    def test_profile_page_edits_in_place_and_shows_bots_text_history_and_lineage(self):
        self.assertIn('id="reg"', self.client.get("/fleet/profiles/developer").text)
        page = regpages.profile_html(self.client, "developer")
        self.balanced(page)
        self.assertIn("<h1>developer</h1>", page)
        self.assertIn('href="/fleet/profiles/new?from=developer">Clone</a>', page)
        # #397: an edit form with what it says and its skills, saved as the next revision with a reason
        self.assertIn('<form class="card reg-form" id="profile-edit"', page)
        self.assertIn("<h2>What it says</h2>", page)
        self.assertIn('<textarea name="responsibilities"', page)
        self.assertIn("Skills · 2", page)      # github-lifecycle and forgejo-lifecycle
        self.assertIn('name="skill" value="github-lifecycle" aria-label="include github-lifecycle" checked>', page)
        self.assertIn('name="mandatory" value="github-lifecycle" aria-label="github-lifecycle mandatory"> read', page)   # neither is mandatory on the seed (#394)
        self.assertIn('name="skill" value="release-notes" aria-label="include release-notes">', page)
        self.assertIn('name="reason" required', page)
        self.assertIn("Save as this board's own version", page)      # a seeded role is served from its file (#1123): no revision number describes its text
        self.assertRegex(page, r'<div class="right">shipped · [0-9a-f]{8} · ')
        self.assertIn("History · 1", page)
        self.assertIn("Bots with this profile · 1", page)
        self.assertIn('<a href="/a/jane">@jane</a>', page)
        self.assertIn('class="reset" data-handle="jane"', page)
        self.assertIn("# Your profile: developer", page)
        self.assertIn("GET http://fleet.example:8080/api/skills/&lt;name&gt;", page)
        self.assertIn("from the shipped developer template", page)
        self.assertIn('data-name="developer" disabled>Delete this profile</button>', page)
        self.assertIn("Not while 1 bot carries it.", page)
        self.assertEqual(page.count("<form"), 3)        # the edit form, the default model and effort (#1049), and the dialog of "Take the shipped one" (#1123)
        self.assertEqual(self.client.get("/api/profiles/nope").status_code, 404)
        # saved: the page shows the new revision, the dropped skill unticked, and the history grown
        self.client.put("/api/profiles/developer", headers=self.human, json={
            "role": "A developer, on Forgejo.", "skills": [{"name": "forgejo-lifecycle", "mandatory": True}],
            "base_revision": 1, "reason": "Forgejo cutover"}).raise_for_status()
        page = regpages.profile_html(self.client, "developer")
        self.balanced(page)
        self.assertIn("Save as rev 3", page)
        self.assertIn("A developer, on Forgejo.", page)
        self.assertIn('name="skill" value="github-lifecycle" aria-label="include github-lifecycle">', page)
        self.assertIn("Skills · 1", page)
        self.assertIn("History · 2", page)
        self.assertIn("Forgejo cutover", page)
        self.assertIn("rev 2 · ", page)
        # a clone appears in the lineage of both
        self.client.post("/api/profiles", headers=self.human, json={
            "name": "developer-2", "role": "Dev two", "skills": [{"name": "release-notes"}], "from": "developer"}).raise_for_status()
        self.assertIn('<a class="chip" href="/fleet/profiles/developer-2">developer-2</a>',
                      regpages.profile_html(self.client, "developer"))
        page = regpages.profile_html(self.client, "developer-2")
        self.assertIn('cloned from <a href="/fleet/profiles/developer">developer</a>', page)
        self.assertIn("No bot carries it yet.", page)
        self.assertIn('data-name="developer-2">Delete this profile</button>', page)

    def test_the_create_form_starts_from_a_template_or_a_profile(self):
        self.assertIn('id="reg"', self.client.get("/fleet/profiles/new").text)
        page = regpages.new_profile_html(self.client)
        self.balanced(page)
        self.assertIn("<h2>Start from</h2>", page)
        for key in ("", "template:developer", "template:artist", "template:lore-writer", "developer", "artist", "lore-writer"):
            self.assertIn(f'data-key="{key}"', page)
        self.assertIn('data-key="developer" aria-pressed="true"', page)     # the default starter: the developer profile
        self.assertIn('data-key="template:developer" aria-pressed="false"', page)
        self.assertIn('name="skill" value="github-lifecycle"', page)
        self.assertIn('name="mandatory" value="release-notes"', page)
        self.assertIn('id="preview"', page)
        page = regpages.new_profile_html(self.client, "artist")
        self.assertIn('data-key="artist" aria-pressed="true"', page)
        self.assertIn('data-key="developer" aria-pressed="false"', page)
        # once the seeded profile is gone, its name picks the template
        self.client.delete("/api/profiles/artist", headers=self.human).raise_for_status()
        page = regpages.new_profile_html(self.client, "artist")
        self.assertIn('data-key="template:artist" aria-pressed="true"', page)
        self.assertNotIn('data-key="artist"', page)
        # the page's data carries the starters and the taken names (a deleted profile's name stays taken)
        data = regpages.new_profile_data(self.client, "artist")
        self.assertEqual(data["taken"], sorted(data["taken"]))
        for name in ("admin", "artist", "developer", "lore-writer"):
            self.assertIn(name, data["taken"])
        self.assertEqual({s["kind"] for s in data["starters"]}, {"blank", "template", "profile"})
        self.assertEqual(data["chosen"], "template:artist")

    def test_a_skills_bots_get_a_new_session_from_its_page(self):
        self.client.put("/api/skills/notes", headers=self.human, json={
            "body": "---\nname: notes\ndescription: Notes.\n---\n\nOne.\n", "base_revision": 0}).raise_for_status()
        page = regpages.skill_html(self.client, "notes")
        self.balanced(page)
        self.assertNotIn('id="src-check"', page)      # #328: nothing to refetch, the board is the source
        self.assertNotIn("Refetch", page)
        self.assertIn("Save as rev 2", page)
        self.assertNotIn('id="reset-all"', page)       # no profile lists it yet
        # a profile that lists it: its bots are the ones to reset
        self.client.post("/api/profiles", headers=self.human, json={
            "name": "scribe", "role": "Scribe", "skills": [{"name": "notes"}]}).raise_for_status()
        self.client.put("/api/fleet/bots/ann", headers=self.human, json={
            "host": "box", "run": True, "harness": "claude", "workspace": "proj", "profile": "scribe"}).raise_for_status()
        self.assertIn('id="reset-all"', regpages.skill_html(self.client, "notes"))
        bot = self.register("wren", "claude-code", "proj")
        self.assertEqual(self.client.post("/api/skills/notes/reset", headers=bot).status_code, 403)
        self.assertEqual(self.client.post("/api/skills/nope/reset", headers=self.human).status_code, 404)
        r = self.client.post("/api/skills/notes/reset", headers=self.human)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["reset"] + list(r.json()["skipped"]), ["ann"])
        r = self.client.post("/api/profiles/developer/reset", headers=self.human)
        self.assertEqual(r.json()["reset"] + list(r.json()["skipped"]), ["jane"])
        self.assertIn('id="reset-all"', regpages.profile_html(self.client, "developer"))

    def test_a_base_skill_is_set_in_the_editor_and_grouped_on_the_list(self):
        # #347: the "who gets it" segment, saved with the revision, and its own group on /fleet
        page = regpages.skill_html(self.client, "github-lifecycle")
        self.assertIn('name="who" value="profiles" checked', page)
        r = self.client.put("/api/skills/house-style", headers=self.human, json={"body": "Short.", "base_revision": 0,
                            "fields": {"description": "How to write.", "base": True}, "reason": "every bot"})
        self.assertEqual(r.status_code, 200, r.text)
        page = regpages.skill_html(self.client, "house-style")
        self.assertIn('name="who" value="base" checked', page)
        self.assertIn("Used by · every bot", page)
        self.assertIn("Refused while every bot has it", page)
        self.assertIn("(mandatory, every bot)", page)
        self.assertRegex(page, r'class="act del-skill"[^>]* disabled')
        Balance(page)

    def test_each_page_loads_and_wires_itself(self):
        c = self.client
        skill = "/api/skills/release-notes"
        page = regpages.smoke(registry_web.SKILL_PAGE_JS, "/fleet/skills/release-notes", "", regpages.routes_for(c, [
            skill + "?json", skill + "/history", "/api/profiles", skill, "/api/me"]))      # /api/me: who may decide a shipped skill (#1061)
        self.assertIn("<h1>release-notes</h1>", page)
        prof = "/api/profiles/developer"
        page = regpages.smoke(registry_web.PROFILE_PAGE_JS, "/fleet/profiles/developer", "", regpages.routes_for(c, [
            prof, prof + "/history", "/api/skills", "/api/fleet", "/api/profiles", "/api/profiles/templates", "/api/fleet/models", "/api/me"]))
        self.assertIn("<h1>developer</h1>", page)
        page = regpages.smoke(registry_web.ROLES_JS, "/roles", "", regpages.routes_for(c, ["/api/profiles", "/api/fleet", "/api/profiles/templates"]), root="roles-root")
        self.assertIn("Roles · ", page)
        page = regpages.smoke(registry_web.NEW_PROFILE_JS, "/fleet/profiles/new", "?from=artist", regpages.routes_for(c, [
            "/api/profiles/templates", "/api/profiles", "/api/skills"]))
        self.assertIn('data-key="artist" aria-pressed="true"', page)

    def test_a_page_for_a_name_that_is_not_there_says_so(self):
        self.assertEqual(self.client.get("/fleet/skills/nope").status_code, 200)         # the shell; the script finds out
        out = regpages._run(registry_web.SKILL_PAGE_JS, "(() => { const r = {}; showMissing(r, 'skill', {status: 404}); return r.innerHTML; })()", None)
        self.assertIn("no skill with that name", out)

    def drawn(self):
        """What the /skills page's script draws from the API: /skills itself is an empty shell (#874)."""
        return draw_skills(json.dumps(self.client.get("/api/skills").json()["skills"]), json.dumps(self.client.get("/api/profiles").json()["profiles"]))

    @unittest.skipUnless(shutil.which("node"), "node is needed to run the page's script")
    def test_a_base_skill_gets_its_own_group_on_the_skills_page_only_when_there_is_one(self):
        # #347, #874: the group is drawn by the page's script from /api/skills; /skills sends none of it
        self.assertNotIn("Base skills ·", self.drawn()["list"], "no group until there is a base skill")
        self.assertNotIn("Base skills", self.client.get("/skills").text.split("<script>")[0])
        r = self.client.put("/api/skills/house-style", headers=self.human, json={"body": "Short.", "base_revision": 0,
                            "fields": {"description": "How to write.", "base": True}, "reason": "every bot"})
        self.assertEqual(r.status_code, 200, r.text)
        out = self.drawn()["list"]
        base, mine, rest, other = out.index("Base skills · every bot · 1"), out.index("house-style"), out.index("Profile skills ·"), out.index("github-lifecycle")
        self.assertLess(base, mine)
        self.assertLess(mine, rest)
        self.assertLess(rest, other)


class Markdown(unittest.TestCase):
    """The preview's Markdown subset is the skill page's script (`md()`), run under node."""

    def md(self, text):
        return regpages._run(registry_web.SKILL_PAGE_JS, "md(JSON.parse(require('fs').readFileSync(0, 'utf8')))", text)

    def test_subset(self):
        html = self.md("# T\n\npara **b** `c`\n\n- a\n- b\n  more\n\n1. one\n2) two\n\n```\nx < y\n```\n")
        self.assertEqual(html, "<h3>T</h3>\n<p>para <b>b</b> <code>c</code></p>\n<ul>\n<li>a</li>\n<li>b more</li>\n</ul>\n"
                               "<ol>\n<li>one</li>\n<li>two</li>\n</ol>\n<pre><code>x &lt; y</code></pre>")

    def test_everything_is_escaped(self):
        self.assertNotIn("<script>", self.md("<script>x</script>\n\n## <b>\n\n- <i>"))


if __name__ == "__main__":
    unittest.main()
