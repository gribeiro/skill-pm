"""scripts/board_shots.py: every wait in ``wait_rendered`` ends by its
deadline, and ``CDP.navigate`` waits for the new document before a test
evaluates in it.

``wait_rendered`` used to ``await document.fonts.ready`` inside its
evaluate with no bound: a font that never loaded held the run until the
socket's own 30 s timeout (a bare TimeoutError, after the 20 s deadline).
An evaluate sent while Chrome swaps documents can go unanswered the same
way, or fail with "Execution context was destroyed".

The fakes run always; the Chrome check needs PM_BROWSER_TESTS=1 (and
Chrome), as every Chrome class."""

import http.server
import importlib.util
import json
import os
import pathlib
import shutil
import socket
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


def load_shots():
    spec = importlib.util.spec_from_file_location(
        "board_shots_deadline", ROOT / "scripts" / "board_shots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


S = load_shots()


class FakeWS:
    """A WebSocket whose replies are scripted: ``answer(msg)`` gives the
    messages Chrome sends after the client sent ``msg``; the socket is
    one end of a pair the other end never writes to, so a read with
    nothing scripted waits for its timeout."""

    def __init__(self, answer):
        self.answer = answer
        self.sock, self._peer = socket.socketpair()
        self.sock.settimeout(30)
        self.queue = []
        self.sent = []

    def send_text(self, text):
        msg = json.loads(text)
        self.sent.append(msg)
        self.queue += self.answer(msg)

    def recv_text(self):
        if self.queue:
            return json.dumps(self.queue.pop(0))
        self.sock.recv(1)  # nothing comes: raises socket.timeout
        raise AssertionError("unreachable")

    def close(self):
        self.sock.close()
        self._peer.close()


def reply(msg, result=None, **extra):
    return dict({"id": msg["id"], "result": result or {}}, **extra)


class WaitRenderedDeadlineTest(unittest.TestCase):
    def cdp(self, answer):
        ws = FakeWS(answer)
        self.addCleanup(ws.close)
        return S.CDP(ws), ws

    def test_an_evaluate_never_answered_ends_at_the_deadline(self):
        cdp, ws = self.cdp(lambda msg: [])
        t0 = time.monotonic()
        with self.assertRaises(S.ShotError) as cm:
            S.wait_rendered(cdp, timeout=1.0)
        took = time.monotonic() - t0
        self.assertIn("did not finish rendering", str(cm.exception))
        self.assertLess(took, 5, "waited %.1f s for a 1 s deadline" % took)
        self.assertEqual(ws.sock.gettimeout(), 30)  # put back

    def test_the_fonts_wait_is_bounded_by_what_is_left(self):
        """The page script races document.fonts.ready against a timer of
        the deadline's remaining milliseconds."""
        sent = []

        def answer(msg):
            sent.append(msg["params"]["expression"])
            return [reply(msg, {"result": {"value": [10, 2]}})]
        cdp, _ = self.cdp(answer)
        S.wait_rendered(cdp, timeout=2.0)
        self.assertGreaterEqual(len(sent), 4)
        for expr in sent:
            self.assertIn("Promise.race([document.fonts.ready", expr)
            ms = int(expr.split("done(false), ")[1].split(")")[0])
            self.assertTrue(0 < ms <= 2000, ms)
        self.assertNotIn("await document.fonts.ready;", S.READY_JS)

    def test_an_evaluate_in_a_document_being_replaced_is_not_ready(self):
        n = []

        def answer(msg):
            n.append(1)
            if len(n) <= 2:
                return [{"id": msg["id"], "error": {
                    "code": -32000, "message": "Execution context was "
                    "destroyed."}}]
            return [reply(msg, {"result": {"value": [10, 2]}})]
        cdp, _ = self.cdp(answer)
        S.wait_rendered(cdp, timeout=5.0)
        self.assertGreaterEqual(len(n), 6)

    def test_other_page_errors_still_raise(self):
        cdp, _ = self.cdp(lambda msg: [reply(msg, {"exceptionDetails": {
            "text": "Uncaught", "exception": {"description": "boom"}}})])
        with self.assertRaises(S.ShotError) as cm:
            S.wait_rendered(cdp, timeout=5.0)
        self.assertIn("boom", str(cm.exception))


class NavigateTest(unittest.TestCase):
    def cdp(self, answer):
        ws = FakeWS(answer)
        self.addCleanup(ws.close)
        return S.CDP(ws), ws

    def test_waits_for_the_load_after_the_reply(self):
        def answer(msg):
            if msg["method"] == "Page.navigate":
                # The old page's load event, queued before the reply, is
                # not this navigation's.
                return [{"method": "Page.loadEventFired", "params": {}},
                        reply(msg, {"frameId": "f", "loaderId": "l"}),
                        {"method": "Page.frameNavigated", "params": {}},
                        {"method": "Page.loadEventFired", "params": {}},
                        {"method": "Page.after", "params": {}}]
            return [reply(msg)]
        cdp, ws = self.cdp(answer)
        cdp.navigate("http://127.0.0.1:1/x")
        self.assertEqual([m["method"] for m in ws.sent],
                         ["Page.enable", "Page.navigate"])
        self.assertEqual(ws.queue, [{"method": "Page.after", "params": {}}])
        cdp.navigate("http://127.0.0.1:1/y")  # Page.enable only once
        self.assertEqual([m["method"] for m in ws.sent],
                         ["Page.enable", "Page.navigate", "Page.navigate"])

    def test_same_document_is_done_at_the_reply(self):
        cdp, _ = self.cdp(lambda msg: [reply(msg, {"frameId": "f"})])
        cdp.navigate("http://127.0.0.1:1/x#y")

    def test_errors_and_the_deadline(self):
        cdp, _ = self.cdp(lambda msg: [reply(msg, {
            "frameId": "f", "loaderId": "l",
            "errorText": "net::ERR_CONNECTION_REFUSED"})])
        with self.assertRaises(S.ShotError) as cm:
            cdp.navigate("http://127.0.0.1:1/")
        self.assertIn("ERR_CONNECTION_REFUSED", str(cm.exception))
        cdp, ws = self.cdp(lambda msg: [reply(msg, {"loaderId": "l"})])
        with self.assertRaises(S.ShotError) as cm:
            cdp.navigate("http://127.0.0.1:1/", timeout=0.5)
        self.assertIn("did not load within", str(cm.exception))
        self.assertEqual(ws.sock.gettimeout(), 30)


PAGE = b"""<!doctype html><title>t</title><p>text in a font that never loads</p>
<script>
// After the load event: a font loading before it holds the load event too.
addEventListener('load', () => setTimeout(() => {
  const f = new FontFace('Never', 'url(/never.woff2)');
  document.fonts.add(f);
  f.load().catch(() => {});
}));
</script>"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class FontsNeverReadyInChrome(unittest.TestCase):
    """A real page whose document.fonts.ready never settles (its font's
    request is never answered): wait_rendered ends at its deadline with
    its own error, not the socket's TimeoutError 30 s later."""

    @classmethod
    def setUpClass(cls):
        if not S.find_chrome():
            raise unittest.SkipTest("Chrome not found")
        done = threading.Event()
        cls.addClassCleanup(done.set)

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/never"):
                    done.wait(60)  # never answered while the test runs
                    return
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(PAGE)))
                self.end_headers()
                self.wfile.write(PAGE)

            def log_message(self, *a):
                pass

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        srv.daemon_threads = True
        threading.Thread(target=srv.serve_forever, args=(0.05,),
                         daemon=True).start()
        cls.addClassCleanup(srv.server_close)
        cls.addClassCleanup(srv.shutdown)
        cls.url = "http://127.0.0.1:%d/" % srv.server_address[1]
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        prof = pathlib.Path(tmp) / "prof"
        prof.mkdir()
        chrome = S.Chrome(S.find_chrome(), prof)
        cls.addClassCleanup(chrome.close)
        chrome.wait_port()
        ws = S.WebSocket(chrome.page_ws_url())
        cls.addClassCleanup(ws.close)
        cls.cdp = S.CDP(ws)

    def test_wait_rendered_ends_at_its_deadline(self):
        self.cdp.navigate(self.url)
        end = time.monotonic() + 10
        while self.cdp.evaluate("document.fonts.status") != "loading":
            self.assertLess(time.monotonic(), end, "the font never started")
            time.sleep(0.05)
        t0 = time.monotonic()
        with self.assertRaises(S.ShotError) as cm:
            S.wait_rendered(self.cdp, timeout=3.0)
        took = time.monotonic() - t0
        self.assertIn("did not finish rendering in 3s", str(cm.exception))
        self.assertLess(took, 8, "waited %.1f s for a 3 s deadline" % took)
        # The page still answers afterwards.
        self.assertEqual(self.cdp.evaluate("1 + 1"), 2)


if __name__ == "__main__":
    unittest.main()
