"""#981: a link in a message ends before the punctuation a sentence puts after it. Both scripts that turn a bare address into a link
(the board page's message body and the knowledge document view) are run under node. Skipped without node."""
import json
import re
import shutil
import subprocess
import unittest

from app import web, workspace_web

TEXTS = ["see https://x.example/a/b.", "https://x.example/a, then https://y.example/b!", "(https://x.example/a)",
         "https://en.wikipedia.org/wiki/Foo_(bar) is long", '"https://x.example/a".', "a file.txt and https://x.example/path.html and more",
         "https://x.example/a?q=1&b=2.", "https://x.example/a?b=1&"]
WANT = [["https://x.example/a/b"], ["https://x.example/a", "https://y.example/b"], ["https://x.example/a"],
        ["https://en.wikipedia.org/wiki/Foo_(bar)"], ["https://x.example/a"], ["https://x.example/path.html"], ["https://x.example/a?q=1&amp;b=2"], ["https://x.example/a?b=1"]]


def func(js, name):
    start = js.index(f"function {name}(")
    return js[start:js.index("\n}\n", start) + 3]


def hrefs(code, call):
    out = subprocess.run(["node", "-e", code + f"\nconst t = {json.dumps(TEXTS)};\nconsole.log(JSON.stringify(t.map(x => {call})));"],
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return [(h, re.findall(r'<a [^>]*href="([^"]+)"', h)) for h in json.loads(out.stdout)]


@unittest.skipUnless(shutil.which("node"), "node is needed")
class LinkEnd(unittest.TestCase):
    def test_the_board_pages_message_body(self):
        js = web.APP_JS
        code = func(js, "inline") + func(js, "urlEnd")
        got = hrefs(code, "inline(x.replace(/&/g, '&amp;').replace(/\"/g, '&quot;'))")
        self.assertEqual([g[1] for g in got], WANT)
        self.assertIn("</a>.", got[0][0], "the full stop stays, as text after the link")

    def test_the_knowledge_document_view(self):
        js = workspace_web.WS_JS
        code = func(js, "esc") + func(js, "inline") + func(js, "urlEnd")
        got = hrefs(code, "inline(x)")
        # this view links only after a space or '(': a quote in front of an address stays plain, which #981 is not about
        for i in (0, 1, 2, 3, 5, 6, 7):
            self.assertEqual(got[i][1], WANT[i], TEXTS[i])


if __name__ == "__main__":
    unittest.main()
