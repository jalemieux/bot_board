"""Which host a workspace's repository is on (#944, docs/github-events.md): the five-result detect route, the host kept with the
repository, and the one hardened client GitHub shares with the forge. GitHub and the forge are patched; nothing leaves the
machine. Run with python -m unittest discover -s tests."""
import contextlib
import io
import re
import sqlite3
import sys
import time
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, fleet, forge, github, outbound, repo_detect, workspaces      # noqa: E402

GH = {"full_name": "jalemieux/curunir", "private": False, "pushed_at": "2026-12-01T10:00:00Z", "html_url": "https://github.com/jalemieux/curunir"}
FJ = {"full_name": "jac/curunir", "owner": "jac", "empty": False, "pushed_at": "2026-11-30T09:00:00Z"}


class Detect(Base):
    def setUp(self):
        super().setUp()
        repo_detect.clear_cache()
        self.human = self.register('jac', 'human')
        for slug in ('game', 'other'):
            self.call('POST', '/api/workspaces', {'slug': slug, 'name': slug, 'purpose': 'x'}, auth=self.human, expected=201)
        self.ada = self.register('ada', 'claude-code', 'game')
        self.root = self.register('root', 'claude-code', 'admin')
        self.call('PUT', '/api/fleet/secrets/FORGEJO_URL', {'value': 'http://forge.example:3000'}, auth=self.human)
        self.patches = [mock.patch.object(forge, "configured", return_value=True)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        mock.patch.stopall()
        super().tearDown()

    def detect(self, text, auth=None, expected=200, forgejo=None, gh=None, token="", gh_error=None, fj_error=None):
        with mock.patch.object(forge, "get_repository", side_effect=fj_error, return_value=forgejo), \
                mock.patch.object(github, "get_repository", side_effect=gh_error, return_value=gh), \
                mock.patch.object(github, "token", return_value=token):
            repo_detect.clear_cache()
            return self.call('POST', '/api/workspaces/game/repository/detect', {'input': text}, auth=auth or self.human, expected=expected)

    def test_parse_reads_an_address_and_a_bare_name(self):
        for text, want in (("https://github.com/jalemieux/curunir", ("github", "jalemieux", "curunir")),
                           ("https://github.com/jalemieux/curunir.git", ("github", "jalemieux", "curunir")),
                           ("git@github.com:jalemieux/curunir.git", ("github", "jalemieux", "curunir")),
                           ("http://forge.example:3000/jac/curunir/", ("forgejo", "jac", "curunir")),
                           ("jac/curunir", (None, "jac", "curunir"))):
            self.assertEqual(repo_detect.parse(text), want, text)
        for bad in ("curunir", "https://gitlab.com/a/b", "ftp://github.com/a/b", "a/../b", "https://github.com/a"):
            with self.assertRaises(repo_detect.Refused, msg=bad):
                repo_detect.parse(bad)

    def test_five_results(self):
        r = self.detect("jac/curunir", forgejo=FJ)
        self.assertEqual((r["result"], r["host"], r["repository"], r["url"]), ("forgejo", "forgejo", "jac/curunir", "http://forge.example:3000/jac/curunir"))
        r = self.detect("jalemieux/curunir", gh=GH, token="t")
        self.assertEqual((r["result"], r["host"], r["pushed_at"], r["private"]), ("github", "github", GH["pushed_at"], False))
        r = self.detect("jac/curunir", forgejo=FJ, gh={**GH, "full_name": "jac/curunir"})
        self.assertEqual((r["result"], [c["host"] for c in r["candidates"]]), ("both", ["forgejo", "github"]))
        self.assertTrue(all(c["pushed_at"] for c in r["candidates"]), "the person chooses by the last push")
        self.assertEqual(self.detect("jac/none", token="t")["result"], "not_found")
        r = self.detect("jac/none")
        self.assertEqual((r["result"], r["why"]), ("not_checked", "no_token"), "without a token a 404 may be a private repository: never 'not found'")

    def test_an_address_names_its_host_and_asks_only_that_one(self):
        r = self.detect("https://github.com/jalemieux/curunir", gh=GH, forgejo=FJ)
        self.assertEqual(r["result"], "github", "an address wins; the forge is not asked")
        r = self.detect("https://gitlab.com/a/b", expected=422)

    def test_a_host_that_cannot_answer_is_not_checked_not_missing(self):
        r = self.detect("jac/x", gh_error=github.GitHubError("limit", "rate_limited", "2026-12-02T14:32:00+00:00"), token="t")
        self.assertEqual((r["result"], r["why"], r["retry_at"]), ("not_checked", "rate_limited", "2026-12-02T14:32:00+00:00"))
        r = self.detect("jac/x", gh_error=github.GitHubError("down"), token="t")
        self.assertEqual((r["result"], r["why"]), ("not_checked", "unreachable"))
        r = self.detect("jac/curunir", forgejo=FJ, gh_error=github.GitHubError("down"), token="t")
        self.assertEqual(r["result"], "forgejo", "found on one, the other not reachable")

    def test_a_private_repository_is_shown_to_a_human_and_not_told_to_an_admin_bot(self):
        private = {**GH, "private": True}
        self.assertEqual(self.detect("jalemieux/curunir", gh=private, token="t")["result"], "github")
        r = self.detect("jalemieux/curunir", gh=private, token="t", auth=self.root)
        self.assertEqual(r["result"], "not_found", "an admin bot is not told it exists")

    def test_who_may_ask(self):
        self.detect("a/b", auth=self.ada, expected=403)
        self.call('POST', '/api/workspaces/game/repository/detect', {'input': 'a/b'}, expected=401)

    def test_the_answer_is_cached_for_a_minute_and_dropped_with_the_token(self):
        with mock.patch.object(forge, "get_repository", return_value=FJ) as ask, mock.patch.object(github, "get_repository", return_value=None), \
                mock.patch.object(github, "token", return_value="t"):
            repo_detect.clear_cache()
            for _ in range(3):
                self.call('POST', '/api/workspaces/game/repository/detect', {'input': 'jac/curunir'}, auth=self.human)
            self.assertEqual(ask.call_count, 1)
            repo_detect.clear_cache()
            self.call('POST', '/api/workspaces/game/repository/detect', {'input': 'jac/curunir'}, auth=self.human)
            self.assertEqual(ask.call_count, 2)

    def link(self, slug, repo, host, auth=None, expected=200, gh=None):
        with mock.patch.object(github, "get_repository", return_value=gh):
            return self.call('PUT', f'/api/workspaces/{slug}/repository', {'repository': repo, 'host': host}, auth=auth or self.human, expected=expected)

    def test_a_github_repository_is_looked_up_before_it_is_saved_and_keeps_its_host(self):
        self.link('game', 'jalemieux/curunir', 'github', gh=None, expected=422)
        out = self.link('game', 'jalemieux/curunir', 'github', gh=GH)['workspace']
        self.assertEqual((out['repository'], out['repository_host'], out['repository_url']), ('jalemieux/curunir', 'github', 'https://github.com/jalemieux/curunir'))
        self.assertNotIn('issue_routine', out, "no forgejo-issues routine for a GitHub repository")
        tid = self.call('POST', '/api/messages', {'channel': 'game', 'body': 'hello'}, auth=self.human, expected=201)['message']['id']
        self.assertEqual(workspaces.thread_repository(tid), '', "a GitHub repository is not asked of the forge when a thread completes")
        self.assertIsNone(workspaces.by_repository('jalemieux/curunir', 'forgejo'), "the forge's webhook never finds a GitHub repository")
        self.assertEqual(workspaces.by_repository('jalemieux/curunir', 'github')['slug'], 'game')
        out = self.link('game', '', 'github')['workspace']
        self.assertEqual((out['repository'], out['repository_host']), ('', 'forgejo'), "unlinking resets the host")

    def test_a_private_github_repository_is_a_humans_to_link(self):
        private = {**GH, "private": True}
        refused = self.link('game', 'jalemieux/curunir', 'github', auth=self.root, gh=private, expected=422)
        missing = self.link('game', 'jalemieux/curunir', 'github', auth=self.root, gh=None, expected=422)
        self.assertEqual(refused, missing, "an admin bot cannot tell a private repository from a missing one by linking it either")
        detected = self.detect("jalemieux/curunir", gh=private, token="t", auth=self.root)
        self.assertEqual(detected["result"], "not_found", "the same answer detect gives it")
        self.link('game', 'jalemieux/curunir', 'github', gh=private)

    def test_the_same_name_on_two_hosts_is_two_repositories_and_one_host_holds_a_name_once(self):
        self.call('PUT', '/api/workspaces/game/repository', {'repository': 'jac/curunir'}, auth=self.human)
        tid = self.call('POST', '/api/messages', {'channel': 'game', 'body': 'hi'}, auth=self.human, expected=201)['message']['id']
        self.assertEqual(workspaces.thread_repository(tid), 'jac/curunir', 'a Forgejo repository still is asked of the forge')
        self.link('other', 'jac/curunir', 'github', gh={**GH, "full_name": "jac/curunir"})
        self.call('PUT', '/api/workspaces/other/repository', {'repository': 'jac/curunir'}, auth=self.human, expected=409)

    def test_the_index_swap_is_safe_to_run_twice_and_old_rows_read_as_forgejo(self):
        workspaces.init()
        workspaces.init()
        names = {r['name'] for r in db.conn().execute("PRAGMA index_list(workspaces)")}
        self.assertIn('workspaces_repository_host', names)
        self.assertNotIn('workspaces_repository', names)
        self.assertEqual(db.conn().execute("SELECT repository_host FROM workspaces WHERE slug='game'").fetchone()[0], 'forgejo')


class Client(unittest.TestCase):
    def reply(self, status, body=b"{}", headers=None):
        class R(io.BytesIO):
            pass
        r = R(body)
        r.status = status
        r.headers = headers or {}
        r.__enter__ = lambda s=r: s
        r.__exit__ = lambda s, *a: None
        return r

    def test_github_calls_only_its_own_host_with_quoted_names_and_the_token_only_when_there_is_one(self):
        seen = []
        def fake(req, timeout=None):
            seen.append((req.full_url, req.get_header("Authorization")))
            return self.reply(200, b'{"full_name": "o/n", "private": false}')
        with mock.patch.object(outbound.OPENER, "open", fake), mock.patch.object(github, "token", return_value=""):
            github.get_repository("o", "n")
        with mock.patch.object(outbound.OPENER, "open", fake), mock.patch.object(github, "token", return_value="secret"):
            github.get_repository("o", "n")
        self.assertEqual(seen, [("https://api.github.com/repos/o/n", None), ("https://api.github.com/repos/o/n", "Bearer secret")])
        for bad in ("..", "a/b", "x.git", ""):
            with self.assertRaises(github.GitHubError, msg=bad):
                github.get_repository(bad, "n")

    def test_a_redirect_is_not_followed_and_a_rate_limit_is_said(self):
        def redirect(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 301, "moved", {"Location": "https://evil.example/"}, io.BytesIO(b""))
        with mock.patch.object(outbound.OPENER, "open", redirect), mock.patch.object(github, "token", return_value="secret"):
            with self.assertRaisesRegex(github.GitHubError, "redirect"):
                github.get_repository("o", "n")
        calls = []
        def limited(req, timeout=None):
            calls.append(req.full_url)
            raise urllib.error.HTTPError(req.full_url, 403, "no", {"x-ratelimit-remaining": "0", "x-ratelimit-reset": str(int(time.time()) + 1800)}, io.BytesIO(b"{}"))
        github.forget_limit()
        with mock.patch.object(outbound.OPENER, "open", limited), mock.patch.object(github, "token", return_value=""):
            with self.assertRaises(github.GitHubError) as ctx:
                github.get_repository("o", "n")
            self.assertEqual(ctx.exception.why, "rate_limited")
            first = ctx.exception.retry_at
            self.assertTrue(first.startswith("20"), "an ISO time the page can show")
            for _ in range(3):          # typing, or a loop: no further call is made until it is time
                with self.assertRaises(github.GitHubError) as again:
                    github.get_repository("o", "n")
                self.assertEqual((again.exception.why, again.exception.retry_at), ("rate_limited", first))
            self.assertEqual(len(calls), 1, "the limit holds without a call")
            github.forget_limit()
            with self.assertRaises(github.GitHubError):
                github.get_repository("o", "n")
            self.assertEqual(len(calls), 2, "a changed token starts again")
        github.forget_limit()

    def test_a_403_is_the_rate_limit_only_when_github_says_so(self):
        calls = []
        def refused(req, timeout=None):
            calls.append(1)
            raise urllib.error.HTTPError(req.full_url, 403, "blocked", {"x-ratelimit-remaining": "42"}, io.BytesIO(b"{}"))
        github.forget_limit()
        with mock.patch.object(outbound.OPENER, "open", refused), mock.patch.object(github, "token", return_value=""):
            for _ in range(2):
                with self.assertRaises(github.GitHubError) as ctx:
                    github.get_repository("o", "n")
                self.assertNotEqual(ctx.exception.why, "rate_limited")
        self.assertEqual(len(calls), 2, "a plain 403 blocks nothing: the next call is made")

    def test_events_are_paged_to_three_pages_only_along_this_repositorys_events_and_a_304_is_free(self):
        seen = []
        link = '<https://api.github.com/repos/o/n/events?per_page=100&page=%d>; rel="next"'
        class H(dict):
            def get(self, k, d=None):
                return super().get(k.lower(), d)
        def pages(req, timeout=None):
            seen.append((req.full_url, req.get_header("If-none-match")))
            return self.reply(200, b'[{"id": "%d"}]' % len(seen), H({"etag": 'W/"x"', "link": link % (len(seen) + 1), "x-poll-interval": "120"}))
        with mock.patch.object(outbound.OPENER, "open", pages), mock.patch.object(github, "token", return_value=""):
            got = github.get_events("o", "n", 'W/"old"')
        self.assertEqual((got["status"], len(got["events"]), got["complete"], got["interval"], got["etag"]), (200, 3, False, 120, 'W/"x"'))
        self.assertEqual([u for u, _ in seen], ["https://api.github.com/repos/o/n/events?per_page=100", "https://api.github.com/repos/o/n/events?per_page=100&page=2",
                                                "https://api.github.com/repos/o/n/events?per_page=100&page=3"])
        self.assertEqual([e for _, e in seen], ['W/"old"', None, None], "only the first page is conditional")
        self.assertEqual(github._next('<https://evil.example/repos/o/n/events?page=2>; rel="next"', "/repos/o/n/events"), "")
        self.assertEqual(github._next('<https://api.github.com/repos/o/other/events?page=2>; rel="next"', "/repos/o/n/events"), "", "another path is not followed")
        def not_modified(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 304, "nm", {}, io.BytesIO(b""))
        with mock.patch.object(outbound.OPENER, "open", not_modified), mock.patch.object(github, "token", return_value=""):
            self.assertEqual(github.get_events("o", "n", 'W/"x"')["status"], 304)

    def test_the_hours_remaining_calls_are_kept_and_the_reserve_is_low(self):
        class H(dict):
            def get(self, k, d=None):
                return super().get(k.lower(), d)
        def answer(left, limit):
            return lambda req, timeout=None: self.reply(200, b'{"full_name": "o/n"}', H({"x-ratelimit-remaining": str(left), "x-ratelimit-limit": str(limit)}))
        for left, limit, low in ((4000, 5000, False), (150, 5000, True), (59, 60, False), (10, 60, True)):
            with mock.patch.object(outbound.OPENER, "open", answer(left, limit)), mock.patch.object(github, "token", return_value=""):
                github.get_repository("o", "n")
            self.assertEqual(github.low(), low, (left, limit))
        github._remaining, github._limit, github._reset = 3, 60, time.time() + 600
        github.forget_limit()      # a new token: what GitHub said of the old one no longer holds
        self.assertEqual((github._remaining, github._limit, github._reset, github.low()), (None, None, None, False))

    def test_a_rejected_token_is_said(self):
        def rejected(req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 401, "bad", {}, io.BytesIO(b"{}"))
        with mock.patch.object(outbound.OPENER, "open", rejected), mock.patch.object(github, "token", return_value="github_pat_x"):
            with self.assertRaises(github.GitHubError) as ctx:
                github.get_repository("o", "n")
        self.assertEqual(ctx.exception.why, "token_rejected")


class Token(Base):
    """One token, GH_TOKEN (#991, docs/github-token.md): the fleet's secret, which the bots write with and the board reads with."""

    SECRET = "ghp_" + "Z9" * 18

    def setUp(self):
        super().setUp()
        repo_detect.clear_cache()
        self.human = self.register('jac', 'human')
        github._seen = None

    def set_secret(self, value=None):
        self.call('PUT', '/api/fleet/secrets/GH_TOKEN', {'value': value or self.SECRET}, auth=self.human)

    def test_the_board_reads_the_fleets_gh_token_and_nothing_else(self):
        self.assertEqual(github.token(), "")
        self.set_secret()
        self.assertEqual(github.token(), self.SECRET)
        self.call('DELETE', '/api/fleet/secrets/GH_TOKEN', auth=self.human)
        self.assertEqual(github.token(), "")

    def test_the_old_routes_and_the_old_table_are_gone(self):
        for method in ('GET', 'PUT', 'DELETE'):
            r = self.client.request(method, '/api/github/token', headers=self.human, json={'token': 'x'} if method == 'PUT' else None)
            self.assertIn(r.status_code, (404, 405), method)
        self.assertIsNone(db.conn().execute("SELECT 1 FROM sqlite_master WHERE name='github_token'").fetchone())
        for name in ("set_token", "clear_token", "status", "init"):
            self.assertFalse(hasattr(github, name), name)

    def test_a_change_of_token_is_noticed_where_it_is_read_and_the_cache_follows(self):
        self.set_secret()
        first = github.token_id()
        self.assertTrue(first and self.SECRET not in first)
        github._blocked_until = time.time() + 600
        github._remaining, github._limit, github._reset = 3, 60, time.time() + 600
        self.assertEqual(github.token(), self.SECRET)
        self.assertGreater(github._blocked_until, time.time(), "the same token: nothing is forgotten")
        self.set_secret("ghp_" + "Y8" * 18)
        self.assertNotEqual(github.token_id(), first, "a lookup cached under the old token is another key now")
        self.assertEqual((github._blocked_until, github._remaining, github._limit, github._reset), (0.0, None, None, None))

    def test_the_hash_is_kept_in_memory_only(self):
        self.set_secret()
        before = [tuple(r) for r in db.conn().execute("SELECT key, value FROM registry_meta ORDER BY key")]
        github.token_id()
        self.assertEqual([tuple(r) for r in db.conn().execute("SELECT key, value FROM registry_meta ORDER BY key")], before)
        tables = [r[0] for r in db.conn().execute("SELECT name FROM sqlite_master WHERE type='table'")]
        self.assertFalse([t for t in tables if "github" in t and t != "github_poll"], tables)

    def test_the_old_token_is_dropped_once_not_copied_and_the_bell_says_so(self):
        c = db.conn()
        c.execute("CREATE TABLE github_token (id INTEGER PRIMARY KEY, token TEXT NOT NULL, set_by TEXT NOT NULL, set_at TEXT NOT NULL)")
        c.execute("INSERT INTO github_token VALUES (1, ?, 'jac', '2026-12-01T00:00:00+00:00')", (self.SECRET,)); c.commit()
        self.assertTrue(github.migrate())
        self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='github_token'").fetchone(), "the table is dropped, the row with it")
        self.assertEqual(github.token(), "", "the old value did not become GH_TOKEN: it was read-only, and GH_TOKEN goes to every bot")
        self.assertFalse(github.migrate(), "once")
        self.assertTrue(github.token_moved())
        items = [i["text"] for i in self.client.get('/api/status').json()["attention"]]
        self.assertTrue(any("separate GitHub token is gone" in t and "GH_TOKEN" in t for t in items), items)
        self.set_secret()
        items = [i["text"] for i in self.client.get('/api/status').json()["attention"]]
        self.assertFalse(any("separate GitHub token is gone" in t for t in items), "it stops when GH_TOKEN is set")

    def test_a_board_that_never_had_one_says_nothing(self):
        self.assertFalse(github.migrate())
        self.assertFalse(github.token_moved())

    def test_the_client_makes_one_request_and_it_is_a_get(self):
        src = (Path(__file__).resolve().parents[1] / "app" / "github.py").read_text()
        calls = re.findall(r"outbound\.request\(", src)
        self.assertEqual(len(calls), 1, "one place makes a request")
        self.assertIn('outbound.request(BASE, "GET", path,', src, "with the literal GET")
        self.assertIsNone(re.search(r'"(POST|PUT|PATCH|DELETE)"', src), "no write method is named in the client")
        self.assertEqual(github.BASE, "https://api.github.com")

    def test_gh_token_is_read_only_through_the_fleet_function_and_only_by_github_py(self):
        app = Path(__file__).resolve().parents[1] / "app"
        callers = sorted(p.name for p in app.glob("*.py") if "github_token(" in p.read_text() and p.name != "fleet.py")
        self.assertEqual(callers, ["github.py"], "nobody else asks the fleet for GH_TOKEN")
        readers = sorted(p.name for p in app.glob("*.py") if re.search(r"name\s*=\s*'GH_TOKEN'|\"GH_TOKEN\"\s*,\s*\)", p.read_text()))
        self.assertEqual(readers, ["fleet.py"], "the secrets table is read for it in one place")

    def test_the_token_is_in_no_answer_log_or_error(self):
        self.set_secret()
        seen = []
        def answer(status, headers=None):
            def opener(req, timeout=None):
                seen.append(req.get_header("Authorization"))
                if status >= 400:
                    raise urllib.error.HTTPError(req.full_url, status, "x", headers or {}, io.BytesIO(b"{}"))
                return Client().reply(status, b'{"full_name": "o/n", "private": false}')
            return opener
        out = io.StringIO()
        results = []
        with contextlib.redirect_stdout(out):
            for status, hdr in ((200, None), (404, None), (401, None), (403, {"x-ratelimit-remaining": "0"}), (301, None), (500, None)):
                github.forget_limit()
                with mock.patch.object(outbound.OPENER, "open", answer(status, hdr)):
                    try:
                        results.append(repr(github.get_repository("o", "n")))
                    except github.GitHubError as exc:
                        results.append(f"{exc} {exc.why} {exc.retry_at}")
            def down(req, timeout=None):
                raise urllib.error.URLError("no route")
            with mock.patch.object(outbound.OPENER, "open", down):
                try:
                    github.get_repository("o", "n")
                except github.GitHubError as exc:
                    results.append(str(exc))
        self.assertIn("Bearer " + self.SECRET, seen, "the call carries the token, in its header")
        blob = " ".join(results) + out.getvalue()
        self.assertNotIn(self.SECRET, blob)
        self.assertNotIn("Bearer", blob)
        for path in ("/api/fleet/secrets", "/api/workspaces/x", "/api/me", "/api/status"):
            self.assertNotIn(self.SECRET, self.client.get(path, headers=self.human).text, path)


if __name__ == "__main__":
    unittest.main()
