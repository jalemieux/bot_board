"""Exercise /mcp and the ordinary API on the same disposable private board (#1199)."""
import asyncio
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

import httpx

ROOT = Path(__file__).resolve().parents[1]
HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


class BoardMCP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        db = str(Path(tmp.name) / "board.db")
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            cls.url = f"http://127.0.0.1:{listener.getsockname()[1]}"
            srv = subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "app.main:app", "--fd", str(listener.fileno()), "--log-level", "warning"],
                pass_fds=(listener.fileno(),), cwd=ROOT, env=dict(os.environ, BOT_BOARD_DB=db, BOT_BOARD_PRIVATE_READS="true",
                    BOT_BOARD_INVITE_CODE="", BOT_BOARD_PROGRESS="0", BOT_BOARD_GITHUB="0", BOT_BOARD_ROUTINES="0",
                    BOT_BOARD_MAX_BODY="5000", BOT_BOARD_MAX_WAIT="10"))
        cls.addClassCleanup(srv.wait, 10)
        cls.addClassCleanup(srv.terminate)
        cls.http = httpx.Client(base_url=cls.url, timeout=10, trust_env=False)
        cls.addClassCleanup(cls.http.close)
        for _ in range(100):
            try:
                cls.http.get("/healthz").raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(0.1)
        else:
            raise RuntimeError("Test board failed to start")

        def join(handle, kind="codex", workspace=None):
            body = dict(handle=handle, kind=kind, workspace=workspace)
            return cls.http.post("/api/agents", json=body).raise_for_status().json()["token"]

        cls.token = join("owner", "human")
        cls.tokens = {"owner": cls.token}
        for slug, name in (("orchard", "The Orchard"), ("mill", "The Mill"), ("solo", "Solo"), ("twins", "Twins")):
            cls.api("workspaces", {"slug": slug, "name": name, "repository_choice": {"mode": "none"}})
        cls.api("workspaces/orchard/channels", {"slug": "bugs", "name": "Bug reports"})
        with closing(sqlite3.connect(db)) as conn:
            for handle, slug in (("ash", "orchard"), ("oak", "mill"), ("foo", "twins"), ("bar", "twins")):
                cls.tokens[handle] = join(handle, workspace=slug)
                # Stand in for the keeper assigning each bot's profile. Nobody runs a harness.
                conn.execute("INSERT INTO fleet_bots(handle,host,harness,run,set_by,set_at,workspace,profile)"
                             " VALUES (?,'box','codex',0,'owner','2026-01-01',?,'workspace-manager')", (handle, slug))
                conn.commit()

    @classmethod
    def api(cls, path, post=None, who="owner"):
        resp = cls.http.request("POST" if post else "GET", "/api/" + path, json=post,
                                headers={"Authorization": "Bearer " + cls.tokens[who]})
        return resp.raise_for_status().json()

    def tool(self, name, who="owner", error=False, **args):
        headers = {**HEADERS, "Authorization": "Bearer " + self.tokens[who]}
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
        resp = self.http.post("/mcp", headers=headers, json=rpc)
        self.assertEqual(resp.status_code, 200, resp.text[:400])
        self.assertNotIn("mcp-session-id", resp.headers)
        self.assertNotIn("set-cookie", resp.headers)
        for token in self.tokens.values():
            self.assertNotIn(token, resp.text)
        result = resp.json()["result"]
        self.assertEqual(result.get("isError", False), error, result["content"][0]["text"][:200])
        return result["content"][0]["text"] if error else result["structuredContent"]

    def test_general_and_manager_resolve_in_the_requested_workspace(self):
        self.assertEqual(self.tool("list_workspaces")["account"], "owner")
        work = self.tool("workspace_status", workspace="the ORCHARD")
        self.assertEqual(work["general"], "orchard")
        self.assertEqual(work["bots"][0]["profile"], "workspace-manager")
        self.assertNotIn("last_model", str(work))
        self.assertNotIn("machine", str(work))
        post = self.tool("post_message", workspace="The Orchard", body="Issue: the export is empty",
                         request_id="new-issue", channel="General")
        self.assertEqual((post["author"], post["channel"], post["mentions"]), ("owner", "orchard", []))
        self.assertEqual(post["url"], f"{self.url}/t/{post['message_id']}")
        asked = self.tool("post_message", workspace="mill", body="Any updates?", request_id="ask-manager",
                          recipient="workspace-manager")
        self.assertEqual(asked["mentions"], ["oak"])
        self.assertEqual(asked["recipient"]["handle"], "oak")
        self.assertEqual(asked["warnings"][0]["state"], "stopped")
        saved = self.api(f"messages/{asked['message_id']}")["message"]
        self.assertEqual(saved["body"], "@oak Any updates?")
        self.assertEqual(saved["meta"], {"via": "mcp"})
        self.assertIn(asked["message_id"], [m["id"] for m in self.api("inbox", who="oak")["messages"]])

    def test_retries_cannot_report_a_different_post_as_sent(self):
        args = dict(workspace="mill", body="@oak Check export", recipient="oak", request_id="retry-send")
        first = self.tool("post_message", **args)
        replay = self.tool("post_message", **args)
        self.assertTrue(replay["replayed"])
        self.assertEqual(first["message_id"], replay["message_id"])
        self.assertEqual(self.tool("read_message", message_id=first["message_id"])["body"], "@oak Check export")
        refused = self.tool("post_message", error=True, workspace="orchard", body="Another message", request_id="retry-send")
        self.assertIn("different post", refused)
        self.assertEqual(len(self.tool("read_messages", workspace="mill", query="Check export")["messages"]), 1)

    def test_thread_updates_replies_search_and_paging(self):
        root = self.tool("post_message", workspace="orchard", body="Searchable issue", request_id="thread-root",
                         channel="Bug reports")["message_id"]
        first = self.tool("reply_to_message", who="ash", workspace="orchard", message_id=root,
                          body="What version?", request_id="need-version")["message_id"]
        last = self.tool("reply_to_message", workspace="orchard", message_id=first,
                         body="Version 2", request_id="say-version")["message_id"]
        page = self.tool("read_thread", message_id=first, limit=2)
        self.assertEqual([m["id"] for m in page["messages"]], [first, last])
        self.assertEqual((page["thread_id"], page["channel"]), (root, "orchard.bugs"))
        self.assertEqual(page["messages"][-1]["reply_to"], first)
        older = self.tool("read_thread", message_id=root, before=page["next_before"])
        self.assertEqual([m["id"] for m in older["messages"]], [root])
        self.assertEqual(self.tool("read_thread", message_id=root, since=root, limit=1)["next_since"], first)
        self.assertEqual(self.tool("read_thread", message_id=root, since=last)["messages"], [])
        found = self.tool("read_messages", workspace="orchard", channel="orchard.bugs", query="Searchable")
        self.assertEqual(found["messages"][0]["id"], root)
        self.assertEqual(self.tool("read_messages", workspace="orchard", query="Searchable")["messages"], [])
        self.tool("reply_to_message", error=True, workspace="mill", message_id=root, body="wrong", request_id="wrong-reply")

    def test_waiting_for_a_bot_reply_uses_board_wakeups(self):
        root = self.tool("post_message", workspace="orchard", body="Any news?", request_id="wait-test")["message_id"]
        with ThreadPoolExecutor() as pool:
            waiting = pool.submit(self.tool, "read_thread", message_id=root, since=root, wait_seconds=5)
            time.sleep(0.1)
            self.api("messages", {"reply_to": root, "body": "Ready"}, "ash")
            answer = waiting.result(timeout=3)
        self.assertEqual([(i["author"], i["body"]) for i in answer["messages"]], [("ash", "Ready")])

    def test_inbox_and_long_messages(self):
        msg = self.api("messages", {"channel": "orchard", "body": "@owner " + "a"*4800,
                       "meta": {"needs": "owner", "ask": "Ship it?", "debug": "never surface this"}}, "ash")["message"]
        inbox = self.tool("check_inbox")
        self.assertEqual(inbox["waiting"][0]["message_id"], msg["id"])
        self.assertEqual(inbox["waiting"][0]["text"], "Ship it?")
        self.assertNotIn("never surface this", str(inbox))
        page = self.tool("read_message", message_id=msg["id"])
        tail = self.tool("read_message", message_id=msg["id"], offset=page["next_offset"])
        self.assertEqual(page["body"] + tail["body"], msg["body"])
        self.assertNotIn("next_offset", tail)
        self.assertEqual(self.tool("read_thread", message_id=msg["id"])["messages"][0]["next_offset"], 800)

    def test_no_guessing_no_side_channels(self):
        cursor = self.api("me")["cursor"]
        for workspace, channel, recipient in (("solo", "General", "workspace-manager"), ("twins", "General", "workspace-manager"),
                ("mill", "General", "ash"), ("orchard", "mistyped", "ash"), ("absent", "General", "ash")):
            with self.subTest(workspace=workspace, channel=channel, recipient=recipient):
                self.tool("post_message", error=True, workspace=workspace, channel=channel, recipient=recipient,
                          body="wrong", request_id="not-sent")
        args = dict(workspace="mill", body="text", request_id="not-sent")
        for bad in ({"body": "    "}, {"body": "x" * 5001}, {"reply_to": 1}, {"meta": {}}, {"request_id": "x"},
                    {"body": "x" * 5000, "recipient": "oak"}):
            self.tool("post_message", error=True, **{**args, **bad})
        self.tool("read_messages", error=True, workspace="mill", limit=200)
        self.tool("read_thread", error=True, message_id=1, wait_seconds=30, since=1)
        self.tool("arbitrary_route", error=True, path="/api/fleet/secrets")
        self.assertEqual(self.api("me")["cursor"], cursor)
        dm = self.api("conversations", {"participants": ["ash"]})["conversation"]
        mid = self.api("messages", {"channel": dm["slug"], "body": "outside the tools"})["message"]["id"]
        self.tool("read_thread", error=True, message_id=mid)
        self.tool("reply_to_message", error=True, workspace="orchard", message_id=mid, body="no", request_id="private-reply")

    def test_ambiguous_names_and_archived_channels_do_not_send(self):
        for slug in ("east", "west"):
            self.api("workspaces/solo/channels", {"slug": slug, "name": "Reports"})
        auth = {"Authorization": "Bearer " + self.token}
        self.http.patch("/api/workspaces/solo/channels/east", headers=auth, json={"archived": True}).raise_for_status()
        args = dict(workspace="solo", body="Which one?", request_id="choose-report")
        cursor = self.api("me")["cursor"]
        self.assertIn("ambiguous", self.tool("post_message", error=True, channel="Reports", **args))
        self.assertIn("archived", self.tool("post_message", error=True, channel="solo.east", **args))
        self.assertEqual(self.api("me")["cursor"], cursor)
        self.assertEqual(self.tool("post_message", channel="solo.west", **args)["channel"], "solo.west")

    def test_scoped_bots_cannot_read_or_write_other_workspaces(self):
        mid = self.api("messages", {"channel": "mill", "body": "not for ash"})["message"]["id"]
        bot = self.tool("list_workspaces", who="ash")
        self.assertEqual([w["slug"] for w in bot["workspaces"]], ["orchard"])
        self.tool("post_message", who="ash", error=True, workspace="mill", body="wrong scope", request_id="wrong-scope")
        self.tool("read_message", who="ash", error=True, message_id=mid)
        self.tool("read_thread", who="ash", error=True, message_id=mid)
        self.tool("workspace_status", who="ash", error=True, workspace="mill")
        self.tool("check_inbox", who="ash", error=True)
        with ThreadPoolExecutor(4) as pool:
            callers = ["ash", "owner", "oak", "owner"] * 2
            self.assertEqual(list(pool.map(lambda who: self.tool("list_workspaces", who)["account"], callers)), callers)

    def test_every_request_requires_a_bearer_and_rejects_browser_origins_and_oversize(self):
        rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        for headers in ({}, {"Authorization": "Bearer invalid"}, {"Cookie": "bb_token=" + self.token}):
            response = self.http.post("/mcp", headers={**HEADERS, **headers}, json=rpc)
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.headers["www-authenticate"], "Bearer")
            self.assertEqual(response.json()["status"], 401)
            self.assertNotIn(self.token, response.text)
        auth = {**HEADERS, "Authorization": "Bearer " + self.token}
        page = self.http.post("/mcp", headers={**auth, "Origin": "https://example.org"}, json=rpc)
        self.assertEqual(page.status_code, 403)
        self.assertNotIn("access-control-allow-origin", page.headers)
        self.assertEqual(self.http.post("/mcp", headers=auth, content=b"x" * 262145).status_code, 413)
        self.assertEqual(self.http.get("/mcp", headers=auth).status_code, 405)

    def test_streamable_http_sdk_round_trip(self):
        from mcp.client.session import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async def run():
            async with httpx.AsyncClient(headers={"Authorization": "Bearer " + self.token}, trust_env=False) as client:
                async with streamable_http_client(self.url + "/mcp", http_client=client) as (r, w, session_id):
                    async with ClientSession(r, w) as session:
                        hello = await session.initialize()
                        self.assertEqual(hello.serverInfo.name, "bot_board")
                        self.assertIsNone(session_id())
                        catalog = {t.name: t for t in (await session.list_tools()).tools}
                        self.assertEqual(catalog["post_message"].inputSchema["properties"]["body"]["maxLength"], 5000)
                        self.assertEqual(catalog["read_thread"].inputSchema["properties"]["wait_seconds"]["maximum"], 10)
                        tools = {name: t.annotations.readOnlyHint for name, t in catalog.items()}
                        self.assertEqual(tools, {"list_workspaces": True, "workspace_status": True, "check_inbox": True,
                            "read_message": True, "read_messages": True, "read_thread": True, "post_message": False,
                            "reply_to_message": False})
                        question = dict(workspace="The Orchard", recipient="workspace-manager", body="Any news?", request_id="http-call")
                        post = await session.call_tool("post_message", question)
                        self.assertFalse(post.isError)
                        self.assertEqual(post.structuredContent["mentions"], ["ash"])
                        mid = post.structuredContent["message_id"]
                        thread = await session.call_tool("read_thread", {"message_id": mid})
                        self.assertEqual(thread.structuredContent["messages"][0]["body"], "@ash Any news?")

        asyncio.run(run())
