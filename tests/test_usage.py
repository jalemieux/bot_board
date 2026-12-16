"""What a bot's runs use (#1050, docs/model-and-usage.md unit 4): the launcher reads usage off the claude result and posts
it, and the board keeps one record per run. Run with python -m unittest discover -s tests."""
import json
import os
import re
import stat
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
os.environ["BOT_BOARD_PROGRESS"] = "0"
from app import db, fleet, progress, usage
from fakes import harness as fh
import test_run_classify as trc
from test_progress import Base


class Board(Base):
    def post_usage(self, auth=None, **body):
        return self.client.post("/api/me/usage", headers=auth or self.bot, json={"run_id": "r1", "harness": "claude", **body})

    def rows(self):
        return [dict(r) for r in db.conn().execute("SELECT * FROM usage_runs ORDER BY run_id")]

    def test_a_record_is_kept_once_and_a_count_not_reported_is_none_not_zero(self):
        r = self.post_usage(model="claude-sonnet-5-5", outcome="ok", input=2, output=4, cache_read=649)
        self.assertEqual((r.status_code, r.json()), (200, {"recorded": True}), r.text)
        self.assertEqual(self.post_usage(input=99).json(), {"recorded": False}, "a repeat is ignored")
        (row,) = self.rows()
        self.assertEqual((row["handle"], row["input"], row["output"], row["cache_read"]), ("edie", 2, 4, 649))
        self.assertIsNone(row["cache_creation"])
        self.assertIsNone(row["reasoning"])

    def test_only_a_bot_posts_and_only_for_itself(self):
        for who in (self.human, self.keeper):
            self.assertEqual(self.post_usage(auth=who).status_code, 403)
        self.assertEqual(self.post_usage(handle="other").json(), {"recorded": True})
        self.assertEqual(self.rows()[0]["handle"], "edie", "a handle in the body is not read")

    def test_values_outside_their_lists_and_caps_are_refused(self):
        bad = [dict(run_id="x" * 65), dict(run_id="-lead"), dict(run_id="a b"), dict(harness="gpt"), dict(outcome="fine"),
               dict(model="--flag"), dict(model="a b"), dict(model="m" * 101), dict(input=-1), dict(output=10 ** 10 + 1),
               dict(input=True), dict(reasoning=1.5)]
        for b in bad:
            with self.subTest(b=b):
                self.assertEqual(self.post_usage(**b).status_code, 422, b)
        self.assertEqual(self.rows(), [])

    def test_the_per_hour_and_per_day_caps_answer_429_and_a_repeat_costs_nothing(self):
        usage.MAX_PER_HOUR = 3
        self.addCleanup(setattr, usage, "MAX_PER_HOUR", 120)
        for i in range(3):
            self.assertEqual(self.post_usage(run_id=f"r{i}").status_code, 200)
        self.assertEqual(self.post_usage(run_id="r9").status_code, 429)
        self.assertEqual(self.post_usage(run_id="r0").json(), {"recorded": False}, "a repeat is not a new record")
        # a day's cap counts what an hour's does not
        usage.MAX_PER_HOUR = 120
        usage.MAX_PER_DAY = 3
        self.addCleanup(setattr, usage, "MAX_PER_DAY", 1000)
        self.assertEqual(self.post_usage(run_id="r10").status_code, 429)

    def test_the_board_stamps_its_own_time_and_clamps_the_bots(self):
        for rid, at in (("past", "2001-01-01T00:00:00Z"), ("future", "2999-01-01T00:00:00Z"), ("junk", "yesterday"), ("naive", "2026-12-10T10:00:00")):
            self.assertEqual(self.post_usage(run_id=rid, at=at).status_code, 200)
        by = {r["run_id"]: r for r in self.rows()}
        self.assertGreater(by["past"]["at"], "2026-01-01", "no earlier than the window before the receive time")
        self.assertLess(by["future"]["at"], "2100", "no later than a few minutes after")
        self.assertEqual(by["junk"]["at"], by["junk"]["received_at"])
        self.assertEqual(by["naive"]["at"], by["naive"]["received_at"])

    def test_records_older_than_90_days_fold_into_days_and_none_stays_none(self):
        for rid, a, b in (("a", 5, None), ("b", 7, None), ("c", None, None)):
            self.post_usage(run_id=rid, model="m", input=a, output=b)
        self.post_usage(run_id="fresh", model="m", input=1)
        db.conn().execute("UPDATE usage_runs SET received_at='2026-01-01T00:00:00+00:00', at='2026-01-01T09:00:00+00:00' WHERE run_id<>'fresh'")
        db.conn().commit()
        self.assertEqual(usage.prune(), 3)
        self.assertEqual([r["run_id"] for r in self.rows()], ["fresh"])
        (day,) = [dict(r) for r in db.conn().execute("SELECT * FROM usage_days")]
        self.assertEqual((day["day"], day["runs"], day["input"], day["output"], day["harness"]), ("2026-01-01", 3, 12, None, "claude"))
        self.post_usage(run_id="d", model="m", input=3, output=2)       # a later fold adds to the same day
        db.conn().execute("UPDATE usage_runs SET received_at='2026-01-01T00:00:00+00:00', at='2026-01-01T10:00:00+00:00' WHERE run_id='d'")
        db.conn().commit()
        progress.sweep()                                              # the sweep prunes
        (day,) = [dict(r) for r in db.conn().execute("SELECT * FROM usage_days")]
        self.assertEqual((day["runs"], day["input"], day["output"]), (4, 15, 2))

    def test_every_outcome_the_launcher_emits_is_one_the_board_accepts(self):     # a 4xx drops the record without a trace
        src = (ROOT / "bin/bot").read_text()
        body = src[src.index("classify_run() {"):src.index("# ---- where a message")]
        emitted = set(re.findall(r'\bo, d = "(\w+)"', body)) | set(re.findall(r"^#   (\w+) +\S", body, re.M)) | {"ok"}
        self.assertGreaterEqual(len(emitted), 10, emitted)
        self.assertEqual(emitted - set(usage.OUTCOMES), set(), "usage.OUTCOMES lacks an outcome classify_run emits")

    def test_the_launchers_model_pattern_is_the_boards(self):
        src = (ROOT / "bin/bot").read_text()
        (lit,) = re.findall(r're\.fullmatch\(r"(\^\[A-Za-z0-9\][^"]*)", model\)', src)
        self.assertEqual(lit, fleet.MODEL_RE.pattern)
        for v in ("claude-sonnet-5-5", "anthropic/claude-3.5:x@1+2", "-flag", "a b", "m" * 101, "", "a\n"):
            self.assertEqual(bool(re.fullmatch(lit, v)), bool(fleet.MODEL_RE.fullmatch(v)), v)

    def test_nothing_else_reads_the_usage_tables(self):         # usage decides nothing
        allowed = {"app/usage.py", "app/db.py"}                  # db.py holds the schema
        for path in list((ROOT / "app").glob("*.py")) + [ROOT / "bin" / n for n in ("bot", "keeper", "routines")]:
            rel = str(path.relative_to(ROOT))
            if rel in allowed or not path.is_file():
                continue
            self.assertIsNone(re.search(r"usage_(runs|days)", path.read_text()), rel + " reads the usage tables")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n).decode()
        self.server.seen.append((self.path, self.headers.get("Authorization"), json.loads(body)))
        code = self.server.codes.pop(0) if self.server.codes else 200
        self.send_response(code); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"{}")

    def log_message(self, *a):
        pass


class Launcher(unittest.TestCase):
    run_steps = trc.Classify.run_steps

    def serve(self, *codes):
        srv = HTTPServer(("127.0.0.1", 0), Handler)
        srv.seen, srv.codes = [], list(codes)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close); self.addCleanup(srv.shutdown)
        old = os.environ.get("TEST_BOARD")
        os.environ["TEST_BOARD"] = "http://127.0.0.1:%d" % srv.server_port
        self.addCleanup(lambda: os.environ.pop("TEST_BOARD") if old is None else os.environ.__setitem__("TEST_BOARD", old))
        return srv

    @staticmethod
    def claude_step(model_usage, iterations, **usage_extra):
        u = {"input_tokens": 99, "output_tokens": 99, "cache_creation_input_tokens": 99, "cache_read_input_tokens": 99,
             "iterations": iterations, **usage_extra}
        return {"stdout": fh.claude_result("ok", usage=u, modelUsage=model_usage, total_cost_usd=0.5), "stderr": "", "exit": 0}

    def spool(self, state):
        p = state / "usage.spool"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def it(self, i, o, cr, cc):
        return {"input_tokens": i, "output_tokens": o, "cache_read_input_tokens": cr, "cache_creation_input_tokens": cc}

    def test_the_iterations_are_summed_and_the_record_is_spooled_when_the_board_is_down(self):
        step = self.claude_step({"claude-sonnet-5-5": {"costUSD": 0.1}}, [self.it(2, 4, 600, 100), self.it(1, 3, 50, 0)])
        rows, state, _ = self.run_steps("claude", [step])
        self.assertEqual(rows[0][1], "ok")
        (rec,) = self.spool(state)
        want = {"harness": "claude", "outcome": "ok", "model": "claude-sonnet-5-5", "input": 3, "output": 7, "cache_read": 650, "cache_creation": 100}
        self.assertEqual({k: rec[k] for k in want}, want)
        self.assertNotIn("cost", json.dumps(rec).lower(), "no cost: total_cost_usd is cumulative over a resumed session")
        self.assertNotIn("reasoning", rec, "the thinking tokens of a turn of two calls are not known")
        last = json.loads((state / "last.json").read_text())
        self.assertIsNone(last["model"], "`model` is what the run was asked to use (#1086); this is what it reported")
        self.assertEqual((last["run_id"], last["usage"]["input"], last["model_ran"]), (rec["run_id"], 3, "claude-sonnet-5-5"))
        self.assertEqual(stat.S_IMODE((state / "usage.spool").stat().st_mode), 0o600)

    def test_one_call_uses_usage_and_its_thinking_tokens(self):
        step = self.claude_step({"claude-opus-5-5": {}}, [], output_tokens_details={"thinking_tokens": 12})
        rows, state, _ = self.run_steps("claude", [step])
        (rec,) = self.spool(state)
        self.assertEqual((rec["input"], rec["output"], rec["cache_read"], rec["cache_creation"], rec["reasoning"]), (99, 99, 99, 99, 12))

    def test_a_harness_that_reports_none_is_not_reported_not_zero(self):
        for harness in ("opencode", "copilot"):
            rows, state, _ = self.run_steps(harness, [fh.step(harness, "ok")])
            (rec,) = self.spool(state)
            self.assertEqual(rec, {"run_id": rec["run_id"], "harness": harness, "outcome": "ok", "at": rec["at"]}, harness)
        rows, state, _ = self.run_steps("claude", [fh.step("claude", "text_ok")])       # no result object
        self.assertEqual(set(self.spool(state)[0]), {"run_id", "harness", "outcome", "at"})

    @staticmethod
    def codex_step(total=None, outcome="ok"):
        done = {"type": "turn.completed", **({"usage": total} if total is not None else {})}
        ev = [{"type": "thread.started", "thread_id": "{SESSION}"}, {"type": "item.completed", "item": {"type": "agent_message", "text": "ok"}}]
        return {"stdout": fh.codex_events(*ev, *([done] if outcome == "ok" else [])), "stderr": "", "exit": 0 if outcome == "ok" else 1}

    @staticmethod
    def cx(i, c, o, r, w=0):
        return {"input_tokens": i, "cached_input_tokens": c, "cache_write_input_tokens": w, "output_tokens": o, "reasoning_output_tokens": r}

    def test_codex_counts_are_the_sessions_running_total_so_each_run_reports_the_difference(self):      # #1159, seen on a real bot
        steps = [self.codex_step(self.cx(21786, 9472, 42, 0)), self.codex_step(self.cx(518652, 488704, 3166, 10)),
                 self.codex_step(self.cx(684331, 621824, 3645, 10))]
        rows, state, _ = self.run_steps("codex", steps)
        recs = self.spool(state)
        key = lambda r: {k: r.get(k) for k in ("input", "output", "cache_read", "cache_creation", "reasoning")}
        self.assertEqual(key(recs[0]), {"input": 12314, "output": 42, "cache_read": 9472, "cache_creation": 0, "reasoning": 0}, "input_tokens counts the cached ones")
        self.assertEqual(key(recs[1]), {"input": (518652 - 488704) - 12314, "output": 3124, "cache_read": 488704 - 9472, "cache_creation": 0, "reasoning": 10})
        self.assertEqual(key(recs[2]), {"input": (684331 - 621824) - 29948, "output": 479, "cache_read": 621824 - 488704, "cache_creation": 0, "reasoning": 0})
        self.assertEqual(sum(r["output"] for r in recs), 3645, "the runs add up to the session's total, each counted once")
        self.assertEqual(sum(r["input"] + r["cache_read"] for r in recs), 684331)
        self.assertEqual(json.loads((state / "last.json").read_text())["usage_total"]["output"], 3645)

    def test_a_codex_run_with_no_total_keeps_the_last_one_for_the_next(self):
        steps = [self.codex_step(self.cx(100, 40, 10, 1)), self.codex_step(outcome="failed"), self.codex_step(self.cx(300, 100, 30, 2))]
        rows, state, _ = self.run_steps("codex", steps)
        recs = self.spool(state)
        self.assertEqual([r.get("output") for r in recs], [10, None, 20], "the failed run reports none, and the next is not charged for it twice")
        self.assertEqual((recs[2]["input"], recs[2]["cache_read"]), (140, 60))

    def test_a_codex_total_that_fell_is_taken_whole_and_a_session_from_an_older_launcher_is_not_guessed(self):
        rows, state, _ = self.run_steps("codex", [self.codex_step(self.cx(900, 100, 50, 0)), self.codex_step(self.cx(100, 10, 5, 0))])
        self.assertEqual([r["output"] for r in self.spool(state)], [50, 5], "a count that restarted is not a negative")
        # the same session again, whose last record has no total (written before this launcher): its earlier runs are not known
        rows, state, _ = self.run_steps("codex", [self.codex_step(self.cx(100, 10, 5, 0))], resumed=True,
                                        files={"last.json": json.dumps({"session": "old-session", "outcome": "ok"})})
        (rec,) = self.spool(state)
        self.assertEqual({k for k in rec} & {"input", "output", "cache_read"}, set(), "the whole session's total is not charged to one run")
        self.assertEqual(json.loads((state / "last.json").read_text())["usage_total"]["output"], 5, "but it is the baseline for the next")

    def test_a_run_that_failed_is_recorded_with_its_outcome(self):
        rows, state, _ = self.run_steps("claude", [fh.step("claude", "limited")])
        self.assertEqual(self.spool(state)[0]["outcome"], "limited")

    def test_each_invocation_has_its_own_run_id_and_the_model_is_the_one_new_since_the_last_run(self):
        a = self.claude_step({"claude-sonnet-5-5": {}}, [self.it(1, 1, 1, 1)])
        b = self.claude_step({"claude-sonnet-5-5": {}, "claude-opus-5-5": {}}, [self.it(1, 1, 1, 1)])
        c = self.claude_step({"claude-sonnet-5-5": {}, "claude-opus-5-5": {}}, [self.it(1, 1, 1, 1)])
        rows, state, _ = self.run_steps("claude", [a, b, c])
        recs = self.spool(state)
        self.assertEqual(len({r["run_id"] for r in recs}), 3)
        self.assertEqual([r.get("model") for r in recs], ["claude-sonnet-5-5", "claude-opus-5-5", None], "ambiguous: not reported")

    def test_the_spool_is_posted_oldest_first_with_the_bots_token_and_emptied(self):
        srv = self.serve()
        step = self.claude_step({"claude-sonnet-5-5": {}}, [self.it(2, 4, 600, 100)])
        rows, state, _ = self.run_steps("claude", [step, step])
        self.assertEqual(self.spool(state), [])
        self.assertEqual([p for p, _, _ in srv.seen], ["/api/me/usage"] * 2)
        self.assertEqual({a for _, a, _ in srv.seen}, {"Bearer tok"})
        self.assertEqual(srv.seen[0][2]["input"], 2)

    def test_a_down_board_keeps_the_record_and_the_next_run_sends_it(self):
        step = self.claude_step({"claude-sonnet-5-5": {}}, [self.it(2, 4, 6, 8)])
        rows, state, scenario = self.run_steps("claude", [step])
        (kept,) = self.spool(state)
        srv = self.serve()
        # the next run: same state dir, board up
        import subprocess, tempfile
        env = {**os.environ, "TEST_STATE": str(state), "HOME": str(state.parent), "FAKE_SCENARIO_DIR": str(scenario),
               "PATH": str(state.parent / "bin") + os.pathsep + os.environ["PATH"], "HARNESS": "claude", "BOT_CLAUDE_FLAGS": ""}
        r = subprocess.run(["bash", "-c", trc.PRELUDE + '\nHARNESS=claude\nRUN_MESSAGES=1\nrun_harness "$STATE" "$STATE/session" p || true'],
                           env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([b["run_id"] for _, _, b in srv.seen][0], kept["run_id"], "the kept record goes first")
        self.assertEqual(len(srv.seen), 2)
        self.assertEqual(self.spool(state), [])

    def test_a_refusal_drops_the_record_and_a_server_error_keeps_it(self):
        step = self.claude_step({"claude-sonnet-5-5": {}}, [self.it(1, 1, 1, 1)])
        self.serve(404)                        # an older board
        rows, state, _ = self.run_steps("claude", [step])
        self.assertEqual(self.spool(state), [], "one try, then dropped")
        self.serve(500)
        rows, state, _ = self.run_steps("claude", [step])
        self.assertEqual(len(self.spool(state)), 1, "kept for the next run")

    def test_posting_with_no_board_in_the_environment_is_not_an_error(self):     # CI has none, and a launcher runs under set -u
        import subprocess, tempfile
        src = (ROOT / "bin/bot").read_text()
        fn = src[src.index("post_usage() {"):src.index("\n}\n", src.index("post_usage() {")) + 3]
        with tempfile.TemporaryDirectory() as d:
            spool = Path(d) / "usage.spool"
            spool.write_text('{"run_id": "a", "harness": "claude"}\n')
            env = {k: v for k, v in os.environ.items() if k not in ("BOARD", "BOARD_TOKEN")}
            r = subprocess.run(["bash", "-euc", fn + '\nSTATE=$1; post_usage', "x", d], env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertTrue(spool.read_text(), "the record is kept for a run that has a board")

    def test_the_spool_is_capped_and_drops_the_oldest(self):
        step = self.claude_step({"claude-sonnet-5-5": {}}, [self.it(1, 1, 1, 1)])
        rows, state, _ = self.run_steps("claude", [step] * 3)
        ids = [r["run_id"] for r in self.spool(state)]
        self.assertEqual(len(ids), 3)
        src = (ROOT / "bin/bot").read_text()
        self.assertIn("[-200:]", src)
        self.assertIn("128 * 1024", src)


if __name__ == "__main__":
    unittest.main()
