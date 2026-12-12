"""#993 (docs/github-token.md, unit 3): `GET /api/github/check`, what the board can learn of `GH_TOKEN` with GET calls only. jean's conditions,
each a test: the permission of setting a fleet secret; rows only for a workspace the asker may manage; the linked repositories plus a count,
never names; per probe the status code and one permission header from a fixed set, never a body; rows capped, the `github.low()` reserve,
repeated calls coalesced; the token in no answer; the typed repository through the board's one parser. Run with python -m unittest
discover -s tests."""
import io
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
from fastapi.testclient import TestClient       # noqa: E402
from app import db, fleet, github, github_check, main, outbound      # noqa: E402

SECRET = "github_pat_" + "Qx7" * 12
BODY_MARK = "BODY-MUST-NOT-BE-SHOWN"


class Reply(io.BytesIO):
    pass


def reply(status, body=b"{}", headers=None):
    r = Reply(body)
    r.status = status
    r.headers = headers or {}
    r.__enter__ = lambda s=r: s
    r.__exit__ = lambda s, *a: None
    return r


class GitHub:
    """A fake api.github.com: `routes` maps a path (without the query) to (status, body, headers)."""

    def __init__(self, routes=None, default=(200, b"{}", {})):
        self.routes, self.default, self.seen = routes or {}, default, []

    def __call__(self, req, timeout=None):
        path = req.full_url.replace("https://api.github.com", "")
        self.seen.append((req.get_method(), path, req.get_header("Authorization")))
        status, body, headers = self.routes.get(path.split("?")[0], self.default)
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "x", headers, io.BytesIO(body))
        return reply(status, body, headers)


class Check(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        self.client = TestClient(main.app)
        self.client.__enter__()
        tok = lambda kind, handle: {"Authorization": "Bearer " + self.client.post("/api/agents", json={"handle": handle, "kind": kind}).json()["token"]}
        self.human = tok("human", "jac")
        self.bot = tok("bot", "mace")
        github._seen = ""
        github.forget_limit()
        github_check._cache.clear()
        fleet.set_secret("GH_TOKEN", SECRET, "jac")

    def tearDown(self):
        self.client.__exit__(None, None, None)
        if hasattr(db._local, "conn"):
            db._local.conn.close()
        self.tmp.cleanup()

    def link(self, slug, repo):
        self.client.post("/api/workspaces", json={"slug": slug, "name": slug, "purpose": "x"}, headers=self.human)
        c = db.conn()
        c.execute("UPDATE workspaces SET repository=?, repository_host='github' WHERE slug=?", (repo, slug))
        c.commit()

    def ask(self, gh, headers="human", query=""):
        with mock.patch.object(outbound.OPENER, "open", gh):
            return self.client.get("/api/github/check" + query, headers=self.human if headers == "human" else headers)

    # ---- who may ask
    def test_a_bot_and_an_anonymous_caller_are_refused_and_no_call_is_made(self):
        gh = GitHub()
        self.assertEqual(self.ask(gh, self.bot).status_code, 403)
        self.assertEqual(self.ask(gh, headers={}).status_code, 401)
        self.assertEqual(gh.seen, [])

    def test_no_token_is_said_without_a_call(self):
        fleet.delete_secret("GH_TOKEN")
        gh = GitHub()
        d = self.ask(gh).json()
        self.assertEqual((d["token"], d["rows"], gh.seen), ("not_set", [], []))

    # ---- the five states
    def test_works_says_that_write_cannot_be_checked_and_makes_only_get_calls(self):
        self.link("game", "jac/curunir")
        gh = GitHub({"/user/repos": (200, b"[]", {})})
        d = self.ask(gh).json()
        row = d["rows"][0]
        self.assertEqual((row["workspace"], row["repository"], row["state"]), ("game", "jac/curunir", "works"))
        self.assertIn("Whether it can write cannot be checked", d["write"])
        self.assertNotIn("write", row["detail"], "the note is said once, in the answer, not in each row")
        self.assertNotIn("jac/curunir", row["detail"], "the row names its repository once")
        self.assertEqual({m for m, _p, _a in gh.seen}, {"GET"})
        self.assertEqual([p for _m, p, _a in gh.seen if p.startswith("/repos")],
                         ["/repos/jac/curunir", "/repos/jac/curunir/issues?per_page=1", "/repos/jac/curunir/pulls?per_page=1"])
        self.assertEqual({a for _m, _p, a in gh.seen}, {"Bearer " + SECRET}, "the token goes to GitHub, in the header, and only there")
        self.assertNotIn(SECRET, self.ask(GitHub()).text)

    def test_a_missing_read_area_names_the_area(self):
        self.link("game", "jac/curunir")
        gh = GitHub({"/repos/jac/curunir/issues": (403, b'{"message": "Resource not accessible"}', {"x-accepted-github-permissions": "issues=read"})})
        row = self.ask(gh).json()["rows"][0]
        self.assertEqual((row["state"], row["missing"]), ("missing", ["Issues"]))
        self.assertIn("cannot read Issues", row["detail"])
        self.assertEqual([p for p in row["probes"] if p["area"] == "issues"], [{"area": "issues", "status": 403, "permission": "issues=read"}])

    def test_a_server_error_on_a_read_area_is_not_checked_not_a_missing_permission(self):
        self.link("game", "jac/curunir")
        for code in (500, 502, 503):
            github_check._cache.clear()
            gh = GitHub({"/repos/jac/curunir/pulls": (code, b"{}", {})})
            row = self.ask(gh).json()["rows"][0]
            self.assertEqual((row["state"], row["missing"]), ("not_checked", []), code)
            self.assertNotIn("Give the token", row["detail"])

    def test_the_cache_is_per_asker(self):
        self.link("game", "jac/curunir")
        other = {"Authorization": "Bearer " + self.client.post("/api/agents", json={"handle": "ana", "kind": "human"}).json()["token"]}
        gh = GitHub()
        self.ask(gh)
        first = len(gh.seen)
        self.ask(gh, other)
        self.assertGreater(len(gh.seen), first, "another asker is a new question")

    def test_a_repository_the_token_does_not_reach_and_one_that_does_not_exist_answer_the_same(self):
        self.link("game", "jac/curunir")
        gh = GitHub({"/repos/jac/curunir": (404, b'{"message": "Not Found"}', {})})
        row = self.ask(gh).json()["rows"][0]
        self.assertEqual(row["state"], "not_reached")
        self.assertEqual(len([p for _m, p, _a in gh.seen if p.startswith("/repos")]), 1, "no further probe on a repository it does not reach")

    def test_a_rejected_token_is_refused_and_stops_after_the_first_call(self):
        self.link("alpha", "o/a")
        self.link("beta", "o/b")
        gh = GitHub(default=(401, b'{"message": "Bad credentials"}', {}))
        d = self.ask(gh).json()
        self.assertEqual([r["state"] for r in d["rows"]], ["refused"])
        self.assertEqual(len(gh.seen), 1)
        self.assertIsNone(d["others"])

    def test_the_rate_limit_and_the_reserve_say_not_checked_and_spend_nothing(self):
        self.link("game", "jac/curunir")
        limited = GitHub(default=(403, b"{}", {"x-ratelimit-remaining": "0", "x-ratelimit-reset": "9999999999"}))
        self.assertEqual(self.ask(limited).json()["rows"][0]["state"], "not_checked")
        github.forget_limit()
        github_check._cache.clear()
        github._remaining, github._limit = 3, 5000
        gh = GitHub()
        d = self.ask(gh).json()
        self.assertEqual(d["rows"][0]["state"], "not_checked")
        self.assertEqual(gh.seen, [], "the reserve means no call")

    # ---- what is never shown
    def test_a_probe_keeps_the_status_and_one_permission_header_from_a_fixed_set_and_never_a_body(self):
        self.link("game", "jac/curunir")
        hdr = {"x-accepted-github-permissions": "issues=read; admin_secrets=write, pull_requests=write"}
        gh = GitHub({"/repos/jac/curunir/issues": (200, b'[{"title": "%s"}]' % BODY_MARK.encode(), hdr)})
        text = self.ask(gh).text
        self.assertNotIn(BODY_MARK, text)
        self.assertNotIn("admin_secrets", text)
        self.assertIn("issues=read; pull_requests=write", text)

    def test_the_count_of_other_repositories_never_names_them(self):
        self.link("game", "jac/curunir")
        many = b"[" + b",".join(b'{"full_name": "secret-org/private-%d"}' % i for i in range(100)) + b"]"
        d = self.ask(GitHub({"/user/repos": (200, many, {})})).json()
        self.assertEqual(d["others"], {"count": 100, "or_more": True})
        self.assertNotIn("secret-org", str(d))
        few = b'[{"full_name": "Jac/Curunir"}, {"full_name": "x/y"}]'
        github_check._cache.clear()
        self.assertEqual(self.ask(GitHub({"/user/repos": (200, few, {})})).json()["others"], {"count": 1, "or_more": False},
                         "a linked repository is not counted among the others, whatever its case")

    # ---- the caps
    def test_rows_are_capped_and_the_rest_is_counted(self):
        for i in range(github_check.ROWS_MAX + 3):
            self.link("w%02d" % i, "o/r%02d" % i)
        gh = GitHub()
        d = self.ask(gh).json()
        self.assertEqual((len(d["rows"]), d["more"]), (github_check.ROWS_MAX, 3))
        self.assertLessEqual(len(gh.seen), 3 * github_check.ROWS_MAX + 1)

    def test_a_repeated_call_is_answered_from_memory_and_a_changed_token_asks_again(self):
        self.link("game", "jac/curunir")
        gh = GitHub()
        self.ask(gh)
        first = len(gh.seen)
        self.ask(gh)
        self.assertEqual(len(gh.seen), first, "the second call costs nothing")
        fleet.set_secret("GH_TOKEN", SECRET + "2", "jac")
        self.ask(gh)
        self.assertGreater(len(gh.seen), first, "a new token is a new question")

    def test_concurrent_callers_are_coalesced(self):
        self.link("game", "jac/curunir")
        gh = GitHub()
        results = []

        def one():
            with mock.patch.object(outbound.OPENER, "open", gh):
                results.append(github_check.check({"kind": "human", "handle": "jac", "workspace_id": None, "is_admin": True}))
        ts = [threading.Thread(target=one) for _ in range(4)]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual(len(results), 4)
        self.assertEqual(len([p for _m, p, _a in gh.seen if p == "/repos/jac/curunir"]), 1, "one probe for four callers")

    # ---- the typed repository
    def test_a_typed_repository_goes_through_the_boards_parser_and_is_not_stored(self):
        gh = GitHub({"/repos/o/n": (404, b"{}", {})})
        d = self.ask(gh, query="?repository=https://github.com/o/n").json()
        self.assertEqual((d["typed"]["repository"], d["typed"]["state"]), ("o/n", "not_reached"))
        self.assertEqual(db.conn().execute("SELECT COUNT(*) FROM workspaces WHERE repository<>''").fetchone()[0], 0)
        for bad in ("..", "a/..", "a b/c", "x"):
            self.assertEqual(self.ask(GitHub(), query="?repository=" + bad).status_code, 422, bad)
        self.assertEqual(self.ask(GitHub(), self.bot, "?repository=o/n").status_code, 403, "not for a bot")

    def test_the_typed_name_is_echoed_as_text_only_and_a_forgejo_address_is_refused(self):
        with mock.patch.object(fleet, "forge_url", return_value="http://forge.example:3000"):
            self.assertEqual(self.ask(GitHub(), query="?repository=http://forge.example:3000/o/n").status_code, 422)

    def test_the_source_has_no_second_way_to_ask(self):
        src = (ROOT / "app" / "github_check.py").read_text()
        for gone in ("outbound", "urllib", "fleet.github_token", "import requests"):
            self.assertNotIn(gone, src, gone)


if __name__ == "__main__":
    unittest.main()
