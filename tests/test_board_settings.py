"""The board's Settings page: POST /api/projects/<name> (pm project set from
the board), the /settings page routes, the Test route's ``model_ids``, the
page's modules and, in headless Chrome (PM_BROWSER_TESTS=1), that an API
key typed in Settings > Models reaches nothing but its one PUT."""
import contextlib
import importlib.util
import json
import os
import pathlib
import re
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import db, model_registry, server
from tests import board_files
from tests.test_model_registry import StubProvider, TempDBCase
from tests.test_server import ServerTestCase

ROOT = pathlib.Path(__file__).resolve().parent.parent


class TestProjectWrite(ServerTestCase):
    def post_raw(self, path, body):
        resp, data = self.request("POST", path, body=body)
        return resp.status, json.loads(data)

    def events(self, kind="project"):
        conn = db.connect()
        try:
            return [e for e in db.list_events(conn, "alpha", limit=50)
                    if e["kind"] == kind]
        finally:
            conn.close()

    def test_sets_fields_and_logs_source(self):
        out = self.post("/api/projects/alpha", {
            "test_cmd": "make test", "auto_merge": False, "max_workers": 3,
            "archive_after_days": 0, "conventions": "Small commits."})
        self.assertEqual(out["test_cmd"], "make test")
        self.assertIs(out["auto_merge"], False)
        self.assertEqual(out["max_workers"], 3)
        self.assertEqual(out["archive_after_days"], 0)
        self.assertEqual(sorted(out["changed"]), ["archive_after_days",
                         "auto_merge", "conventions", "max_workers",
                         "test_cmd"])
        ev = self.events()[0]
        self.assertEqual(ev["data"]["source"], "local-board")
        self.assertEqual(ev["data"]["changes"]["max_workers"]["new"], 3)
        rc, out, _ = self.pm("project", "show", "-p", "alpha", "--json")
        self.assertEqual((rc, json.loads(out)["test_cmd"]), (0, "make test"))

    def test_no_change_logs_nothing(self):
        before = len(self.events())
        out = self.post("/api/projects/alpha", {"goal": "ship it"})
        self.assertEqual(out["changed"], [])
        self.assertEqual(len(self.events()), before)

    def test_errors_name_the_field_and_change_nothing(self):
        cases = [({"max_workers": 0}, "max_workers"),
                 ({"max_workers": "x"}, "max_workers"),
                 ({"archive_after_days": 5000}, "archive_after_days"),
                 ({"auto_push": "yes"}, "auto_push"),
                 ({"goal": 5}, "goal"),
                 ({"base": "  "}, "base"),
                 ({"worker_model": "nope"}, "worker_model"),
                 ({"goal": "new", "max_workers": -1}, "max_workers"),
                 ({"bogus": 1}, "bogus")]
        for body, field in cases:
            with self.subTest(body=body):
                status, out = self.post_raw("/api/projects/alpha", body)
                self.assertEqual(status, 400, out)
                self.assertEqual(out.get("field"), field)
        self.assertEqual(self.get("/api/projects/alpha")["goal"], "ship it")
        status, out = self.post_raw("/api/projects/alpha", {})
        self.assertEqual(status, 400)
        status, out = self.post_raw("/api/projects/nope", {"goal": "x"})
        self.assertEqual(status, 404)

    def test_worker_model_must_be_enabled(self):
        conn = db.connect()
        model_registry.add(conn, "gpt", provider="openai", model_id="g")
        model_registry.set_enabled(conn, "gpt", False)
        conn.close()
        status, out = self.post_raw("/api/projects/alpha",
                                    {"worker_model": "gpt"})
        self.assertEqual((status, out["field"]), (400, "worker_model"))
        self.assertIn("disabled", out["error"])
        self.assertEqual(self.post("/api/projects/alpha", {
            "worker_model": "sonnet"})["worker_model"], "sonnet")

    def test_auto_push_resumes_a_paused_push(self):
        conn = db.connect()
        db.log_event(conn, "alpha", "push_failed", None, {"error": "x"})
        conn.close()
        out = self.post("/api/projects/alpha", {"auto_push": True})
        self.assertTrue(out["push_resumed"])
        ev = self.events("push_resumed")[0]
        self.assertEqual(ev["data"]["source"], "local-board")
        out = self.post("/api/projects/alpha", {"auto_push": True})
        self.assertNotIn("push_resumed", out)

    def test_origin_guard(self):
        resp, _ = self.request("POST", "/api/projects/alpha",
                               body={"goal": "x"},
                               headers={"Origin": "http://evil.example"})
        self.assertEqual(resp.status, 403)

    def test_settings_pages_serve_the_board(self):
        for path in ("/settings", "/settings/", "/settings/models",
                     "/settings/server/"):
            with self.subTest(path=path):
                resp, data = self.request("GET", path)
                self.assertEqual(resp.status, 200)
                self.assertIn(b'id="board"', data)
        for path in ("/settings/a/b", "/settings/Models", "/settingsx"):
            with self.subTest(path=path):
                resp, _ = self.request("GET", path)
                self.assertEqual(resp.status, 404)


class TestFetchModels(TempDBCase):
    def test_test_route_lists_model_ids(self):
        stub = self.stub(ids=("b-model", "a-model", "a-model"))
        model_registry.add(self.conn, "local", provider="openai-compatible",
                           model_id="a-model", base_url=stub.base)
        r = model_registry.test_model(self.conn, "local")
        self.assertTrue(r["ok"])
        self.assertEqual(r["model_ids"], ["a-model", "b-model"])
        self.assertTrue(r["model_listed"])


class TestModules(unittest.TestCase):
    def test_features_and_shortcut(self):
        feats = board_files.features()
        for name in ("settings", "settings-project", "settings-board",
                     "settings-models", "settings-model-form",
                     "settings-model-build"):
            self.assertIn(name, feats)
            self.assertGreaterEqual(feats[name][1], 210)
            self.assertLessEqual(feats[name][1], 219)
        self.assertIn("Open Settings", board_files.page())
        self.assertIn("html.view-settings", board_files.css())

    def test_key_field_is_write_only(self):
        build = board_files.read("settings-model-build.js")
        m = re.search(r'f\.key = el\("input"\);(.*?)wrap\.key =', build, re.S)
        self.assertIsNotNone(m)
        self.assertIn('f.key.type = "password"', m.group(1))
        self.assertIn('f.key.autocomplete = "off"', m.group(1))
        self.assertNotIn(".name", m.group(1))
        for name in ("settings.js", "settings-project.js", "settings-board.js",
                     "settings-models.js", "settings-model-form.js",
                     "settings-model-build.js"):
            code = re.sub(r"(?m)^\s*//.*$", "", board_files.read(name))
            with self.subTest(module=name):
                self.assertIsNone(re.search(
                    r"localStorage|sessionStorage|console\.", code), name)
        form = board_files.read("settings-model-form.js")
        # The key goes into the PUT's body and the field is emptied there.
        self.assertIn("var body = { key: input.value };\n  input.value = \"\";",
                      form)
        self.assertIn('api("PUT", "/api/models/" + enc(name) + "/key", body)',
                      form)


# ---------------------------------------------------------------- browser

def _shots():
    spec = importlib.util.spec_from_file_location(
        "board_shots", ROOT / "scripts" / "board_shots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


SHOTS = _shots()
CHROME = SHOTS.find_chrome()
KEY = "sk-SETTINGS-PLANTED-9fQ2xL7mW4"


class _CDP(SHOTS.CDP):
    """CDP that keeps the events it reads past (network requests)."""

    def __init__(self, ws):
        super().__init__(ws)
        self.events = []

    def call(self, method, reply_within=None, **params):
        self.next_id += 1
        mid = self.next_id
        self.ws.send_text(json.dumps({"id": mid, "method": method,
                                      "params": params}))
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise SHOTS.ShotError(str(msg["error"]))
                return msg.get("result", {})
            if "method" in msg:
                self.events.append(msg)


# Like every Chrome class, only with PM_BROWSER_TESTS=1: it was the one
# Chrome start in the default check, so every parallel check.sh on a shared
# machine launched a Chrome under load ("Chrome did not open its DevTools
# port in 20s"), and the browser sweep, which finds Chrome classes by that
# flag, never ran it. The default check keeps the static guard
# (TestModules.test_key_field_is_write_only).
BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER and CHROME,
                     "set PM_BROWSER_TESTS=1 (and install Chrome) to run "
                     "Chrome checks")
class TestKeyStaysSecretInBrowser(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(tmp, "unused.db")})
        env.start()
        stack.callback(env.stop)
        os.environ.pop("PM_SECRETS", None)
        self.dbfile = os.path.join(tmp, "pm.db")
        conn = db.connect(self.dbfile)
        db.upsert_project(conn, "demo", goal="g", base="main")
        conn.close()
        srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        srv.quiet = True
        stack.callback(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        stack.callback(srv.shutdown)
        self.base = srv.url.rstrip("/")
        self.stub = StubProvider()
        stack.callback(self.stub.stop)
        prof = pathlib.Path(tmp) / "profile"
        prof.mkdir()
        chrome = SHOTS.Chrome(CHROME, prof)
        stack.callback(chrome.close)
        chrome.wait_port()
        ws = SHOTS.WebSocket(chrome.page_ws_url())
        stack.callback(ws.close)
        self.cdp = _CDP(ws)
        for m in ("Page.enable", "Runtime.enable", "Network.enable"):
            self.cdp.call(m)

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def wait(self, expr, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if self.js("!!(%s)" % expr):
                return
            time.sleep(0.05)
        self.fail("timed out: " + expr)

    def click(self, sel, timeout=10):
        # The point is read in one CDP call and clicked in the next; a
        # re-render in between (the model list updates after Save) moves
        # the target and the click lands elsewhere. Click only once the
        # target is enabled, is what's under its centre (or its label),
        # and is in the same place on two reads in a row.
        expr = ("(() => { const n = document.querySelector(%s);"
                " if (!n || n.disabled) return null;"
                " n.scrollIntoView({block: 'center'});"
                " const r = n.getBoundingClientRect();"
                " const x = r.x + r.width / 2, y = r.y + r.height / 2;"
                " const hit = document.elementFromPoint(x, y);"
                " const ok = hit && (hit === n || n.contains(hit) ||"
                " [...(n.labels || [])].some(l => l.contains(hit)));"
                " return ok ? [x, y] : null; })()" % json.dumps(sel))
        end = time.monotonic() + timeout
        last = None
        while True:
            xy = self.js(expr)
            if xy and xy == last:
                break
            if time.monotonic() > end:
                self.fail("not clickable: " + sel)
            last = xy
            time.sleep(0.05)
        for kind in ("mousePressed", "mouseReleased"):
            self.cdp.call("Input.dispatchMouseEvent", type=kind, x=xy[0],
                          y=xy[1], button="left", clickCount=1)

    def type(self, sel, text):
        self.click(sel)
        self.cdp.call("Input.insertText", text=text)

    def navigate(self, url, timeout=90):
        """Page.navigate, then its Page.loadEventFired, before any
        evaluate: one sent while Chrome swaps the documents can go
        unanswered (a TimeoutError 30 s later; see Browser.open in
        tests/test_board_leftovers_3.py). Events read here are kept."""
        cdp = self.cdp
        cdp.next_id += 1
        mid = cdp.next_id
        cdp.ws.send_text(json.dumps({"id": mid, "method": "Page.navigate",
                                     "params": {"url": url}}))
        end = time.monotonic() + timeout
        replied, was = False, cdp.ws.sock.gettimeout()
        try:
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    self.fail("%s did not load within %d s" % (url, timeout))
                cdp.ws.sock.settimeout(left)
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("id") == mid:
                    if "error" in msg or msg.get("result", {}).get("errorText"):
                        self.fail("navigating to %s: %s" % (url, msg))
                    replied = True
                elif "method" in msg:
                    cdp.events.append(msg)
                    if replied and msg["method"] == "Page.loadEventFired":
                        return
        finally:
            cdp.ws.sock.settimeout(was)

    def test_key_reaches_only_its_put(self):
        self.navigate(self.base + "/settings/models?project=demo")
        self.wait("document.querySelector('.model-row')")
        self.click("#model-add")
        self.click("input[name=mf-provider][value=openai-compatible]")
        self.type("#mf-name", "local")
        self.type("#mf-model_id", "gpt-test")
        self.type("#mf-base_url", self.stub.base)
        self.type("#mf-key", KEY)
        self.click(".mf-actions .primary")
        self.wait("!document.querySelector('.mf-key-hint').hidden")
        hint = self.js("document.querySelector('.mf-key-hint span')"
                       ".textContent")
        self.assertEqual(hint, "Key saved, ends in " + KEY[-4:])
        self.click(".mf-actions button:nth-of-type(1)")  # Test
        self.wait("/Works/.test(document.querySelector("
                  "'.model-form .model-result').textContent)")
        time.sleep(0.3)

        page = self.js("document.documentElement.outerHTML + [...document"
                       ".querySelectorAll('input, textarea')].map(i => "
                       "i.value).join('\\n') + location.href")
        stored = self.js("JSON.stringify(Object.assign({}, localStorage)) +"
                         " JSON.stringify(Object.assign({}, sessionStorage))"
                         " + document.cookie")
        self.assertNotIn(KEY, page)
        self.assertNotIn(KEY, stored)
        sent = [e["params"]["request"] for e in self.cdp.events
                if e["method"] == "Network.requestWillBeSent"]
        with_key = [(r["method"], r["url"]) for r in sent
                    if KEY in json.dumps(r)]
        self.assertEqual(with_key, [("PUT", self.base +
                                     "/api/models/local/key")])
        # The server stored it (file backend next to the temp DB) and the
        # provider stub got it as a bearer token from the Test.
        conn = db.connect(self.dbfile)
        try:
            self.assertTrue(model_registry.resolve_key(conn, "local") == KEY)
        finally:
            conn.close()
        self.assertIn("Bearer " + KEY,
                      self.stub.requests[-1]["headers"].values())


if __name__ == "__main__":
    unittest.main()
