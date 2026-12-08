"""#1039: GET /api/forge/check answers the Forgejo wiring as the board sees it, one row per question, from a human who manages the secrets,
with GET calls only and no value in a row. A local server stands in for Forgejo."""
import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_workspaces import Base                    # noqa: E402
from app import db, fleet, forge, hooks             # noqa: E402

TOKEN = "tok-secret-value-1234"


class Fake:
    """version: the answer of /api/v1/version; user: (status, login); repos: how many the search finds; seen: (method, path, authorization)."""
    def __init__(self):
        self.version, self.user, self.repos, self.seen = "17.0.2", (200, "fleet"), 1, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, status, data=None):
                raw = json.dumps(data).encode() if data is not None else b""
                self.send_response(status); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)

            def do_GET(self):
                outer.seen.append(("GET", self.path, self.headers.get("Authorization")))
                if self.path == "/api/v1/version":
                    return self.reply(200, {"version": outer.version}) if outer.version else self.reply(404)
                if self.path == "/api/v1/user":
                    status, login = outer.user
                    return self.reply(status, {"login": login} if status == 200 else {"message": "no"})
                if self.path.startswith("/api/v1/repos/search"):
                    return self.reply(200, {"data": [{"full_name": "fleet/x"}] * outer.repos})
                self.reply(404)

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = "http://127.0.0.1:%d" % self.server.server_port
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def stop(self):
        self.server.shutdown(); self.server.server_close()


class ForgeCheck(Base):
    def setUp(self):
        super().setUp()
        self.human = self.register("jac", "human")
        self.fake = Fake()
        self.addCleanup(self.fake.stop)

    def secrets(self, url=None, token=TOKEN):
        c = db.conn()
        for name, value in (("FORGEJO_URL", url), ("FORGEJO_TOKEN", token)):
            c.execute("DELETE FROM fleet_secrets WHERE name=?", (name,))
            if value:
                c.execute("INSERT INTO fleet_secrets(name,value,set_by,set_at) VALUES (?,?,?,?)", (name, value, "jac", db.now()))
        c.commit()

    def rows(self):
        return {r["name"]: r for r in self.call("GET", "/api/forge/check", auth=self.human)["checks"]}

    def test_a_working_wiring_is_all_ok_and_no_value_is_in_an_answer(self):
        self.secrets(self.fake.url)
        hooks.set_secret("forgejo", "hook-secret", "jac")
        answer = self.call("GET", "/api/forge/check", auth=self.human)
        rows = {r["name"]: r for r in answer["checks"]}
        self.assertEqual({k: v["state"] for k, v in rows.items()},
                         {"address": "ok", "token": "ok", "reach": "ok", "login": "ok", "repositories": "ok", "webhook": "unknown"})
        self.assertIn("fleet", rows["login"]["detail"])
        self.assertFalse(answer["ok"], "a webhook that has not delivered yet is not ok")
        self.assertNotIn(TOKEN, json.dumps(answer)); self.assertNotIn("hook-secret", json.dumps(answer))
        self.assertTrue(all(m == "GET" for m, _, _ in self.fake.seen), "the board only reads")
        self.assertEqual([a for m, p, a in self.fake.seen if p == "/api/v1/version"], [None], "the version call carries no token")

    def test_no_address_and_no_token_say_so_and_what_to_do(self):
        self.secrets(None, None)
        rows = self.rows()
        self.assertEqual((rows["address"]["state"], rows["token"]["state"]), ("wrong", "wrong"))
        self.assertIn("FORGEJO_URL", rows["address"]["fix"])
        self.assertIn("repair forge", rows["token"]["fix"])
        self.assertEqual((rows["reach"]["state"], rows["login"]["state"], rows["repositories"]["state"]), ("unknown", "unknown", "unknown"))
        self.assertEqual(self.fake.seen, [], "nothing to ask without an address")

    def test_an_address_the_board_cannot_reach_says_where_it_asked_from(self):
        self.secrets("http://127.0.0.1:9")
        rows = self.rows()
        self.assertEqual(rows["reach"]["state"], "wrong")
        self.assertIn("127.0.0.1 is the container itself", rows["reach"]["fix"])
        self.assertEqual(rows["login"]["state"], "unknown")

    def test_a_refused_token_is_wrong_and_the_repositories_are_not_asked(self):
        self.secrets(self.fake.url)
        self.fake.user = (401, "")
        rows = self.rows()
        self.assertEqual((rows["reach"]["state"], rows["login"]["state"], rows["repositories"]["state"]), ("ok", "wrong", "unknown"))
        self.assertIn("refused", rows["login"]["detail"]); self.assertIn("repair forge", rows["login"]["fix"])
        self.assertFalse(any(p.startswith("/api/v1/repos/search") for _, p, _ in self.fake.seen))

    def test_a_forge_that_is_not_forgejo_and_a_token_of_another_account_are_said(self):
        self.secrets(self.fake.url)
        self.fake.version = None
        self.assertEqual(self.rows()["reach"]["state"], "wrong")
        self.fake.version = "17.0.2"; self.fake.user = (200, "someone")
        self.assertIn("not fleet", self.rows()["login"]["detail"])

    def test_no_repository_is_said_as_such_and_a_delivered_webhook_is_ok(self):
        self.secrets(self.fake.url)
        self.fake.repos = 0
        self.assertIn("no repository yet", self.rows()["repositories"]["detail"])
        self.assertEqual(self.rows()["webhook"]["state"], "wrong")
        hooks.set_secret("forgejo", "s", "jac")
        db.conn().execute("UPDATE hooks SET last_at=?, last_event='issues', last_outcome='posted' WHERE name='forgejo'", (db.now(),)); db.conn().commit()
        self.assertEqual(self.rows()["webhook"]["state"], "ok")

    def test_a_word_the_forge_sends_is_plain_text_in_a_row(self):      # jean: a lookalike service could send escape sequences
        self.secrets(self.fake.url)
        self.fake.version = "17\x1b[31m.0\x07" + "x" * 200
        self.fake.user = (200, "fl\x1b[2Jeet")
        rows = self.rows()
        self.assertNotIn("\x1b", json.dumps(rows) + rows["reach"]["detail"] + rows["login"]["detail"])
        self.assertNotIn("\x07", rows["reach"]["detail"])
        self.assertLess(len(rows["reach"]["detail"]), 140)

    def test_only_a_human_may_ask(self):
        bot = self.register("ada", "claude-code")
        self.call("GET", "/api/forge/check", auth=bot, expected=403)
        self.call("GET", "/api/forge/check", expected=401)


if __name__ == "__main__":
    unittest.main()
