"""#1106: which pull requests can merge. Verdict parsing is pinned with review texts from this board (PRs #471, #1076, #1078, #1101, #1108).
Run with python -m unittest discover -s tests."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import db, fleet, forge, readiness, registry, workspaces

REVIEWS = {   # real review endings and openings, shortened
    "jean good": "bot jean, board thread 27208\n\nSecurity review of PR #1108 at a2ad46d.\n\nNo key file is touched.\n\nGood to merge from a security view.",
    "gina good after colon": "bot gina, board thread 27208\n\nArchitect review of a2ad46d (no key file touched; read app/usage_web.py, no contradiction): good to merge from the architect's side.\n\nTwo captions.",
    "gina not yet then good": "bot gina, board thread 27208. Architect review of b0aaf10.\n\nNot yet: one change, in the records; the rest is good.\n\nGood to merge from the architect's side once the records are in.",
    "not yet bold": "bot gina, board thread 1\n\nI read the diff.\n\n**Not yet: two leaks of scope.**\n\nNot yet. Item 1 first.",
    "not yet then good mid-sentence": "bot gina, board thread 1. Architect review (docs/architecture.md): not yet, five changes, then good to merge, and the merge waits.",
    "conditional": "bot gina, board thread 1. After that one edit: good to merge, with the merge waiting on the wake.",
    "withdrawn": "bot gina, board thread 1\n\nMy good to merge on 36ebaf6 is withdrawn: the diff changed since.",
    "withdrawn no words": "bot gina, board thread 1\n\nMy verdict on 36ebaf6 is withdrawn.",
    "not yet withdrawn then good": "bot gina, board thread 1\n\nMy earlier Not yet is withdrawn. Good to merge now.",
    "comment": "bot gina, board thread 1\n\nA question: why a dash and not a zero?",
    "gina good after review of sha colon": "bot gina, board thread 29088\n\nArchitect review of 820dc13: good to merge from the architecture side. No key file.",
    "gina not yet after review of sha colon": "bot gina, board thread 29088\n\nArchitect review of 820dc13: not yet, one change: say it in the guide.",
    "not good after review of sha colon": "bot gina, board thread 1\n\nArchitect review of 820dc13: not good to merge, the test fails.",
    "colon after something else": "bot gina, board thread 1\n\nThe review of the plan: good to merge is not a thing I said.",
}


class Verdicts(unittest.TestCase):
    def test_real_texts(self):
        v = {k: readiness.verdict(t) for k, t in REVIEWS.items()}
        self.assertEqual(v["jean good"], "good")
        self.assertEqual(v["gina good after colon"], "good")
        self.assertEqual(v["gina not yet then good"], "not yet", "Not yet at a clause start wins over a later good")
        self.assertEqual(v["not yet bold"], "not yet")
        self.assertEqual(v["not yet then good mid-sentence"], "not yet", "'): not yet' opens a clause")
        self.assertEqual(v["conditional"], "", "a good that starts after a colon of prose is not a verdict")
        self.assertEqual(v["gina good after review of sha colon"], "good", "#1196: 'review of <commit>:' opens a clause")
        self.assertEqual(v["gina not yet after review of sha colon"], "not yet")
        self.assertEqual(v["not good after review of sha colon"], "")
        self.assertEqual(v["colon after something else"], "", "only 'review of <commit>:' is a boundary, not any colon")
        self.assertEqual(v["withdrawn"], "")
        self.assertEqual(v["comment"], "")
        self.assertEqual(v["withdrawn no words"], "")
        self.assertEqual(v["not yet withdrawn then good"], "good", "a clause-start good wins over a withdrawal word")

    def test_a_withdrawal_without_the_words_good_to_merge_still_withdraws(self):
        roles = {"architect": ["gina"]}
        rs = [{"id": 1, "body": REVIEWS["gina good after colon"], "commit_id": "x"}, {"id": 2, "body": REVIEWS["withdrawn no words"], "commit_id": "x"}]
        self.assertEqual(readiness.latest_by_role(rs, roles, "x")["architect"]["verdict"], "withdrawn")
        rs.append({"id": 3, "body": REVIEWS["not yet withdrawn then good"], "commit_id": "x"})
        self.assertEqual(readiness.latest_by_role(rs, roles, "x")["architect"]["verdict"], "good")

    def test_hostile_text_costs_little_time(self):
        import time
        for body in ("bot gina\n" + "\n" * 100_000, "bot gina " + " " * 100_000 + ". Good to merge", ". " * 50_000, ")" + " " * 100_000, "\n \t" * 40_000):
            t = time.perf_counter()
            readiness.verdict(body)
            readiness.latest_by_role([{"id": 1, "body": body, "commit_id": "x"}], {"architect": ["gina"]}, "x")
            self.assertLess(time.perf_counter() - t, 0.5, repr(body[:12]))

    def test_text_past_the_cap_is_not_read(self):
        self.assertEqual(readiness.verdict("x\n" * readiness.TEXT_CAP + "Good to merge"), "")

    def test_signer(self):
        self.assertEqual(readiness.signer(REVIEWS["jean good"]), "jean")
        self.assertEqual(readiness.signer("hello bot jean"), "")

    def review(self, rid, key, commit):
        return {"id": rid, "body": REVIEWS[key], "commit_id": commit, "dismissed": False}

    def test_latest_review_counts_and_comments_do_not_replace(self):
        roles = {"architect": ["gina"], "security-engineer": ["jean"]}
        rs = [self.review(1, "jean good", "aaa"), self.review(2, "gina good after colon", "bbb"), self.review(3, "comment", "bbb")]
        got = readiness.latest_by_role(rs, roles, "bbb")
        self.assertEqual(got["architect"], {"verdict": "good", "by": "gina", "commit": "bbb", "on_head": True})
        self.assertFalse(got["security-engineer"]["on_head"])
        rs.append(self.review(4, "withdrawn", "bbb"))
        self.assertEqual(readiness.latest_by_role(rs, roles, "bbb")["architect"]["verdict"], "withdrawn")
        rs.append(self.review(5, "not yet bold", "bbb"))
        self.assertEqual(readiness.latest_by_role(rs, roles, "bbb")["architect"]["verdict"], "not yet")

    def test_a_signature_of_no_role_counts_for_none(self):
        r = {"id": 1, "body": "bot mallory, board thread 1\n\nGood to merge from a security view.", "commit_id": "x"}
        self.assertEqual(readiness.latest_by_role([r], {"security-engineer": ["jean"]}, "x"), {})

    def test_dismissed_is_skipped(self):
        r = dict(self.review(1, "jean good", "x"), dismissed=True)
        self.assertEqual(readiness.latest_by_role([r], {"security-engineer": ["jean"]}, "x"), {})


class Build(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.DB_PATH = os.path.join(self.tmp.name, "board.db")
        db._local = threading.local()
        db.init(); fleet.init(); workspaces.init(); registry.init()
        self.addCleanup(self.tmp.cleanup)
        readiness.clear_cache()
        p = mock.patch.object(fleet, "hosts", lambda: []); p.start(); self.addCleanup(p.stop)
        self.ws = {"id": 1}
        team = {"roles": [{"profile": "architect", "have": ["gina"]}, {"profile": "security-engineer", "have": ["jean"]},
                          {"profile": "developer", "have": ["bert"]}]}
        self.reviews = {7: [{"id": 1, "body": REVIEWS["jean good"], "commit_id": "h7"}, {"id": 2, "body": REVIEWS["gina good after colon"], "commit_id": "h7"}],
                        8: [{"id": 3, "body": REVIEWS["jean good"], "commit_id": "old8"}], 9: []}
        self.ci = {"h7": "success", "h8": "success", "h9": "pending"}
        pulls = [{"number": n, "title": "t%d" % n, "head": {"sha": "h%d" % n}, "mergeable": m, "updated_at": "z",
                  "labels": [{"name": "bot:bert"}, {"name": "thread:5"}]} for n, m in ((7, True), (8, True), (9, False))]
        for target, val in [(workspaces, dict(repository=lambda ws: "jac/bot_board", repository_host=lambda ws: "forgejo", team=lambda ws: team)),
                            (forge, dict(open_pulls=lambda f, n, **k: pulls, pull_reviews=lambda f, n, **k: self.reviews[n],
                                         pull_files=lambda f, n, **k: [{"filename": "app/x.py"}],
                                         commit_status=lambda f, s, **k: {"state": self.ci[s]}))]:
            for k, v in val.items():
                p = mock.patch.object(target, k, v); p.start(); self.addCleanup(p.stop)

    def test_assessments(self):
        got = {p["number"]: p for p in readiness.build(self.ws)["pulls"]}
        self.assertEqual(got[7]["assessment"], {"state": "owner merges", "reasons": []})
        self.assertEqual(got[7]["files"], ["app/x.py"])
        self.assertEqual((got[7]["thread"], got[7]["owner"]), ("5", "bert"))
        r8 = got[8]["assessment"]["reasons"]
        self.assertTrue(any("architect" in x for x in r8) and any("not the head" in x for x in r8), r8)
        r9 = got[9]["assessment"]["reasons"]
        self.assertIn("CI is pending", r9)
        self.assertIn("it conflicts with main; bert rebases", r9)

    def pull(self, **k):
        return mock.patch.object(forge, "open_pulls", lambda f, n, **kw: [dict({"number": 7, "head": {"sha": "h7"}, "mergeable": True, "labels": [{"name": "bot:bert"}]}, **k)])

    def state(self, files=None, ci="none", changed=None):
        self.ci["h7"] = ci
        self.files = files
        with self.pull(changed_files=changed if changed is not None else len(files)), mock.patch.object(forge, "pull_files", lambda f, n, **k: [{"filename": x} for x in files]):
            readiness.clear_cache()
            return readiness.build(self.ws)["pulls"][0]["assessment"]

    def test_docs_only_needs_no_ci_but_code_does(self):
        self.assertEqual(self.state(["docs/a.md", "README.md"])["state"], "owner merges")
        self.assertIn("CI is none", self.state(["docs/a.md", "app/x.py"])["reasons"])
        self.assertIn("CI is failure", self.state(["docs/a.md"], ci="failure")["reasons"])
        self.assertIn("CI is none", self.state(["docs/a.md"], ci="none", changed=51)["reasons"], "a page of files short of the count is not docs-only")

    def test_only_string_filenames_are_kept(self):
        with self.pull(), mock.patch.object(forge, "pull_files", lambda f, n, **k: [{"filename": 5}, {"filename": "a.md"}, {}]):
            readiness.clear_cache()
            self.assertEqual(readiness.build(self.ws)["pulls"][0]["files"], ["a.md"])

    def test_mergeable_not_known_yet_is_a_reason(self):
        self.ci["h7"] = "success"
        with self.pull(mergeable=None):
            readiness.clear_cache()
            self.assertIn("mergeable not known yet", readiness.build(self.ws)["pulls"][0]["assessment"]["reasons"])

    def test_owner_can_work_comes_from_bot_state(self):
        hosts = [{"reporting": True, "bots": [{"handle": "Bert"}, {"handle": "other"}]}]
        with mock.patch.object(fleet, "hosts", lambda: hosts), mock.patch.object(
                fleet, "bot_state", lambda b, r: {"can_work": b["handle"] == "Bert"}):
            readiness.clear_cache()
            self.assertTrue(readiness.build(self.ws)["pulls"][0]["owner_can_work"])
        with mock.patch.object(fleet, "hosts", lambda: hosts), mock.patch.object(
                fleet, "bot_state", lambda b, r: {"can_work": False}):
            readiness.clear_cache()
            self.assertFalse(readiness.build(self.ws)["pulls"][0]["owner_can_work"])

    def test_a_build_past_its_deadline_reads_no_more(self):
        with mock.patch.object(readiness, "DEADLINE", -1):
            readiness.clear_cache()
            ans = readiness.build(self.ws)
        self.assertTrue(all(p["assessment"]["state"] == "blocked" and "not read" in p["error"] for p in ans["pulls"]))

    def test_required_reviewers_come_from_the_roles_table(self):
        with mock.patch.object(workspaces, "team", lambda ws: {"roles": [{"profile": "developer", "have": ["bert"]}]}):
            readiness.clear_cache()
            ans = readiness.build(self.ws)
        self.assertEqual(ans["required"], [])
        self.assertEqual(ans["pulls"][0]["assessment"]["state"], "blocked", "no named reviewers is never a yes")

    def test_a_pull_without_a_bot_owner_is_ready_for_the_human(self):
        with mock.patch.object(forge, "open_pulls", lambda f, n, **k: [{"number": 7, "head": {"sha": "h7"}, "mergeable": True, "labels": []}]):
            readiness.clear_cache()
            self.assertEqual(readiness.build(self.ws)["pulls"][0]["assessment"]["state"], "ready")

    def test_cap_and_note(self):
        many = [{"number": n, "head": {"sha": "h7"}, "labels": []} for n in range(1, readiness.PULL_CAP + 5)]
        with mock.patch.object(forge, "open_pulls", lambda f, n, **k: many), mock.patch.object(forge, "pull_reviews", lambda f, n, **k: []):
            readiness.clear_cache()
            ans = readiness.build(self.ws)
        self.assertEqual((len(ans["pulls"]), ans["truncated"]), (readiness.PULL_CAP, True))
        self.assertIn("agreement wins", ans["note"])
        self.assertIn("as their text signs", ans["as_signed"])

    def test_a_forge_error_on_one_pull_blocks_only_it(self):
        def boom(f, n, **k):
            if n == 8:
                raise forge.ForgeError("slow")
            return self.reviews[n]
        with mock.patch.object(forge, "pull_reviews", boom):
            readiness.clear_cache()
            got = {p["number"]: p["assessment"]["state"] for p in readiness.build(self.ws)["pulls"]}
        self.assertEqual((got[7], got[8]), ("owner merges", "blocked"))

    def test_the_first_forge_error_ends_the_asking(self):
        calls = []

        def boom(f, n, **k):
            calls.append(n)
            raise forge.ForgeError("hung")
        with mock.patch.object(forge, "pull_reviews", boom):
            readiness.clear_cache()
            ans = readiness.build(self.ws)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(ans["pulls"]), 3)
        self.assertTrue(all(p["assessment"]["state"] == "blocked" for p in ans["pulls"]))

    def test_concurrent_callers_build_once(self):
        n = []
        real = forge.open_pulls

        def slow(f, c, **k):
            n.append(1); time.sleep(0.3)
            return real(f, c, **k)
        import time
        with mock.patch.object(forge, "open_pulls", slow):
            readiness.clear_cache()
            ts = [threading.Thread(target=readiness.build, args=(self.ws,)) for _ in range(4)]
            [t.start() for t in ts]; [t.join() for t in ts]
        self.assertEqual(len(n), 1)

    def test_no_repository(self):
        with mock.patch.object(workspaces, "repository", lambda ws: ""):
            with self.assertRaises(ValueError):
                readiness.build(self.ws)


if __name__ == "__main__":
    unittest.main()
