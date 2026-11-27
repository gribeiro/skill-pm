"""The board's write token (mask-gaps-s11-b, agent-text-via-board-api).

Every write route under /api/ needs the page token the server puts in the
served index.html (``X-PM-Token``), so an agent or script on the same
machine can't write through the board's API by accident (its text would be
stored as the user's, as typed). The routes are enumerated from the route
registry, so a new write route is covered without editing this file. The
page side (static/api.js) is run in node against a real server, restarted
in between to make the page's token stale. Chrome checks need
PM_BROWSER_TESTS=1."""
import contextlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest

from pmtool import db, routes, server
from tests import board_files
from tests.test_server import ServerTestCase

NODE = shutil.which("node")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
META_RE = re.compile(r'<meta name="pm-write-token" content="([^"]+)">')


def write_routes():
    return [r for r in routes.table() if r.method != "GET"]


def concrete(r):
    """A path that reaches route ``r``: each <name> segment filled in."""
    for fill in ("x", "zz-none"):
        parts = [fill if s.startswith("<") else s for s in r.segments]
        found = routes.match(r.method, parts)
        if found and found[0] is r:
            return "/api/" + "/".join(parts)
    return "/api/" + "/".join("x" if s.startswith("<") else s
                              for s in r.segments)


class TestEveryWriteRouteNeedsTheToken(ServerTestCase):
    def refused(self, method, path, token, **headers):
        hdrs = {server.TOKEN_HEADER: token}
        hdrs.update(headers)
        resp, data = self.request(method, path, body={}, headers=hdrs)
        return resp, json.loads(data or b"null")

    def test_registry_has_write_routes(self):
        methods = {r.method for r in write_routes()}
        self.assertTrue({"POST", "PUT", "DELETE"} <= methods, methods)
        self.assertGreater(len(write_routes()), 20)

    def test_no_token_or_a_wrong_one_is_refused_on_every_write_route(self):
        for r in write_routes():
            path = concrete(r)
            for token, why in ((None, "missing"), ("not-the-token", "wrong"),
                               (self.srv.write_token[:-1], "wrong")):
                with self.subTest(route=repr(r), token=why):
                    resp, out = self.refused(r.method, path, token)
                    self.assertEqual(resp.status, 403, out)
                    self.assertEqual(out, {"error": server.TOKEN_REFUSED})
                    self.assertEqual(
                        resp.getheader(server.TOKEN_REFUSED_HEADER), why)
                    if token:
                        self.assertNotIn(token, json.dumps(out))

    def test_qa_reproduction_curl_with_origin_and_no_token(self):
        # What QA did: curl to the board with Origin (and Host) set, as the
        # page would send them, to add a comment and edit notes.
        origin = "http://" + self.host
        for method, path, body in (
                ("POST", "/api/comments/alpha/api",
                 {"text": "agent text sk-ant-" + "a" * 40}),
                ("POST", "/api/tasks/alpha/api", {"notes": "agent notes"})):
            with self.subTest(path=path):
                resp, data = self.request(method, path, body=body, headers={
                    "Origin": origin, server.TOKEN_HEADER: None})
                self.assertEqual(resp.status, 403, data)
                self.assertIn("use the board, or the pm CLI",
                              json.loads(data)["error"])
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual(db.get_task(conn, "alpha", "api")["notes"] or "", "")
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM comments")
                         .fetchone()[0], 0)

    def test_the_page_token_lets_writes_through(self):
        page = self.request("GET", "/")[1].decode()
        (tok,) = META_RE.findall(page)
        self.assertEqual(tok, self.srv.write_token)
        out = self.post("/api/tasks/alpha/api", {"notes": "typed"},
                        headers={server.TOKEN_HEADER: tok,
                                 "Origin": "http://" + self.host})
        self.assertEqual(out["notes"], "typed")
        # Every page route gets the same token; GETs never need it.
        for path in ("/squads", "/settings/models"):
            self.assertEqual(META_RE.findall(
                self.request("GET", path)[1].decode()), [tok])
        self.get("/api/tasks?project=alpha", headers={server.TOKEN_HEADER: None})

    def test_origin_still_checked_first(self):
        resp, out = self.refused("POST", "/api/tasks/alpha/api",
                                 self.srv.write_token,
                                 Origin="http://evil.example")
        self.assertEqual(resp.status, 403)
        self.assertIn("cross-origin", out["error"])
        self.assertIsNone(resp.getheader(server.TOKEN_REFUSED_HEADER))

    def test_plugin_write_routes_get_the_guard(self):
        paths = [r.path for r in write_routes() if r.path.startswith("x/")]
        self.assertTrue(paths)
        resp, _ = self.refused("POST", "/api/x/hello/greet/a", None)
        self.assertEqual(resp.status, 403)

    def test_token_is_per_process_and_never_logged_or_stored(self):
        other = server.BoardServer("127.0.0.1", 0)
        self.addCleanup(other.server_close)
        self.assertNotEqual(other.write_token, self.srv.write_token)
        self.assertGreaterEqual(len(self.srv.write_token), 40)
        self.srv.quiet = False
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.post("/api/tasks/alpha/api", {"notes": "logged?"})
            self.refused("POST", "/api/tasks/alpha/api", "wrong-one")
        self.srv.quiet = True
        self.assertIn("POST /api/tasks/alpha/api", err.getvalue())
        self.assertNotIn(self.srv.write_token, err.getvalue())
        conn = db.connect()
        self.addCleanup(conn.close)
        for (data,) in conn.execute("SELECT data FROM events"):
            self.assertNotIn(self.srv.write_token, data or "")
        # Only the server holds it: nothing else in pmtool reads or writes it.
        for dirpath, _, files in os.walk(os.path.join(ROOT, "pmtool")):
            for name in files:
                if name.endswith(".py") and name != "server.py":
                    with open(os.path.join(dirpath, name),
                              encoding="utf-8") as f:
                        self.assertNotRegex(f.read(), r"\.write_token\b", name)


class TestPageSide(unittest.TestCase):
    def test_api_js_sends_the_token_on_writes(self):
        js = board_files.read("api.js")
        self.assertIn('var TOKEN_META = \'meta[name="pm-write-token"]\';', js)
        self.assertIn('if (method !== "GET" && method !== "HEAD") writeHeaders(opts.headers);', js)
        self.assertIn('r.headers.get("X-PM-Token-Refused")', js)
        # The one raw write outside api() (a keepalive save on page hide).
        self.assertIn("headers: writeHeaders({", board_files.read("prefs.js"))
        for name in board_files.MODULES + board_files.SCRIPTS:
            text = board_files.read(name)
            if name == "api.js":
                continue
            for m in re.finditer(r'method: ?"(POST|PUT|DELETE)"', text):
                self.assertIn("writeHeaders", text[m.start():m.start() + 300], name)

    def test_index_html_head_is_untouched(self):
        # The meta is added when the page is served, not in the file.
        self.assertNotIn("pm-write-token", board_files.read("index.html"))
        html = server.board_assets.with_write_token(
            board_files.page(), server.TOKEN_META, "abc")
        self.assertIn('<meta charset="utf-8">\n<meta name="pm-write-token" content="abc">', html)


@unittest.skipUnless(NODE, "node is not installed")
class TestStalePageRecovers(unittest.TestCase):
    """A page from before a server restart holds an old token: its next
    write is refused, api.js fetches the page again for the new token and
    retries once, so the write (and the text typed into it) goes through."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        conn = db.connect(self.dbfile)
        db.upsert_project(conn, "alpha")
        db.add_task(conn, "alpha", "api", "Build the API")
        conn.close()

    def serve(self, port=0):
        srv = server.BoardServer("127.0.0.1", port, db_path=self.dbfile)
        srv.quiet = True
        t = threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True)
        t.start()

        def stop():
            srv.shutdown()
            srv.server_close()
            t.join(5)
        return srv, stop

    def node(self, port, token, script):
        stub = ("export function $(id) { return null; }\n")
        api = board_files.read("api.js").replace('from "/state.js"', 'from "./state.mjs"')
        run = """
const base = "http://127.0.0.1:%d";
let content = %s;
const meta = { getAttribute: () => content, setAttribute: (k, v) => { content = v; } };
globalThis.document = { querySelector: (s) => s.indexOf("pm-write-token") >= 0 ? meta : null };
globalThis.DOMParser = class { parseFromString(html) {
  const m = /<meta name="pm-write-token" content="([^"]*)">/.exec(html);
  return { querySelector: () => m ? { getAttribute: () => m[1] } : null }; } };
const real = globalThis.fetch, log = [];
globalThis.fetch = (p, o) => { log.push(((o && o.method) || "GET") + " " + p); return real(base + p, o); };
const { api } = await import("./api.mjs");
const out = { steps: [] };
async function step(name, f) {
  log.length = 0;
  try { const v = await f(); out.steps.push([name, "ok", log.slice(), v === undefined ? null : v]); }
  catch (e) { out.steps.push([name, "error", log.slice(), e.message, e.status]); }
}
%s
out.meta = content;
console.log(JSON.stringify(out));
""" % (port, json.dumps(token), script)
        for name, text in (("state.mjs", stub), ("api.mjs", api), ("run.mjs", run)):
            with open(os.path.join(self.tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, "--no-warnings", os.path.join(self.tmp, "run.mjs")],
                             capture_output=True, text=True, timeout=60, cwd=self.tmp)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout.strip().splitlines()[-1])

    def test_write_after_a_restart_refetches_the_token_and_retries(self):
        old, stop = self.serve()
        port, stale = old.port, old.write_token
        stop()
        new, stop = self.serve(port)  # pm serve --ensure: same port, new process
        self.addCleanup(stop)
        self.assertNotEqual(new.write_token, stale)
        out = self.node(port, stale, """
await step("typed", () => api("POST", "/api/tasks/alpha/api", { notes: "typed by the user" }).then(t => t.notes));
await step("again", () => api("POST", "/api/tasks/alpha/api", { notes: "second" }).then(t => t.notes));
await step("read", () => api("GET", "/api/tasks?project=alpha").then(d => d.tasks.length));
await step("two tabs' worth at once", () => Promise.all([
  api("PUT", "/api/prefs", { scope: "global", key: "board.show-closed", value: true }),
  api("PUT", "/api/prefs", { scope: "global", key: "board.show-closed", value: null })]).then(() => "both"));
""")
        steps = {s[0]: s for s in out["steps"]}
        self.assertEqual(steps["typed"][1:], ["ok", ["POST /api/tasks/alpha/api", "GET /",
                                                     "POST /api/tasks/alpha/api"], "typed by the user"])
        self.assertEqual(steps["again"][1:], ["ok", ["POST /api/tasks/alpha/api"], "second"])
        self.assertEqual(steps["read"][1:], ["ok", ["GET /api/tasks?project=alpha"], 1])
        self.assertEqual(steps["two tabs' worth at once"][1], "ok")
        self.assertEqual(out["meta"], new.write_token)
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        self.assertEqual(db.get_task(conn, "alpha", "api")["notes"], "second")

    def test_concurrent_refused_writes_fetch_the_page_once(self):
        srv, stop = self.serve()
        self.addCleanup(stop)
        out = self.node(srv.port, "stale", """
await step("both", () => Promise.all([
  api("POST", "/api/tasks/alpha/api", { notes: "a" }),
  api("POST", "/api/tasks/alpha/api", { notes: "b" })]).then(() => "ok"));
""")
        (s,) = out["steps"]
        self.assertEqual(s[1], "ok", s)
        self.assertEqual(s[2].count("GET /"), 1, s)
        self.assertEqual(s[2].count("POST /api/tasks/alpha/api"), 4, s)

    def test_no_retry_loop_and_other_403s_are_not_retried(self):
        srv, stop = self.serve()
        self.addCleanup(stop)
        # A page that can't get a token (the fetched page has none): one
        # refusal, one refetch, the server's message, no loop.
        out = self.node(srv.port, "stale", """
globalThis.DOMParser = class { parseFromString() { return { querySelector: () => null }; } };
await step("no token anywhere", () => api("POST", "/api/tasks/alpha/api", { notes: "x" }));
""")
        (s,) = out["steps"]
        self.assertEqual(s[1:], ["error", ["POST /api/tasks/alpha/api", "GET /"],
                                 server.TOKEN_REFUSED, 403])
        # A 403 for another reason (a reserved pref) is not retried.
        out = self.node(srv.port, srv.write_token, """
await step("reserved", () => api("PUT", "/api/prefs", { scope: "global", key: "plugins.disabled", value: "x" }));
""")
        (s,) = out["steps"]
        self.assertEqual((s[1], s[2], s[4]), ("error", ["PUT /api/prefs"], 403), s)


class TestAgentsAreTold(unittest.TestCase):
    """Each agent-facing instruction says to write only through pm, and
    none of them, nor the code that runs agents, calls the board's API."""
    RULE = re.compile(r"[Ww]rite\s+to\s+the\s+task\s+store\s+only\s+through\s+`pm`;\s+never\s+call\s+"
                      r"the\s+board's\s+HTTP\s+API")

    def read(self, *parts):
        with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
            return f.read()

    def test_every_instruction_has_the_line(self):
        from pmtool import squad_runtime
        for name, text in (("SKILL.md", self.read("skills", "pm", "SKILL.md")),
                           ("CONTRIBUTING.md", self.read("CONTRIBUTING.md")),
                           ("LEAD_RULES", squad_runtime.LEAD_RULES),
                           ("assistant_prompt.md",
                            self.read("pmtool", "templates", "assistant_prompt.md"))):
            with self.subTest(name):
                self.assertRegex(re.sub(r'"\s*"', "", text), self.RULE)
        # The skill says it twice: its own rule and the line for worker briefs.
        self.assertEqual(len(self.RULE.findall(self.read("skills", "pm", "SKILL.md"))), 2)

    def test_agent_code_makes_no_http_calls(self):
        files = [os.path.join("skills", "pm", "SKILL.md"),
                 os.path.join("pmtool", "templates", "assistant_prompt.md")]
        files += [os.path.join("pmtool", n) for n in os.listdir(os.path.join(ROOT, "pmtool"))
                  if re.match(r"(assistant|squad|worker|lead).*\.py$", n)]
        for name in files:
            with self.subTest(name):
                # Lines that tell agents not to use the API don't count.
                text = "\n".join(l for l in self.read(name).splitlines()
                                  if "HTTP API" not in l and "HTTP\n" not in l)
                self.assertNotRegex(text,
                                    r"\bcurl\b|urlopen|HTTPConnection|/api/(?!x/)")


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPageWritesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_3 import Browser
        cls.b = Browser(cls)
        cls.b.size(1280, 800)

    def test_page_writes_and_recovers_after_a_restart(self):
        b = self.b
        b.open("/")
        tok = b.js("document.querySelector('meta[name=pm-write-token]').content")
        self.assertTrue(tok)
        put = ("import('/api.js').then(m => m.api('PUT', '/api/prefs', {scope: 'global',"
               " key: 'board.show-closed', value: %s})).then(() => 'ok', e => e.message)")
        self.assertEqual(b.js(put % "true"), "ok")
        # A server restart (pm serve --ensure) gives a new token; the open
        # page still holds the old one. (A real restart ends the process;
        # here the keep-alive connection would outlive a stopped server, so
        # the new process is simulated by a new token.)
        import urllib.parse
        srv = _server_on(urllib.parse.urlsplit(b.url).port)
        srv.write_token = "new-" + tok[::-1]
        self.assertEqual(b.js(put % "null"), "ok")
        self.assertEqual(b.js("document.querySelector('meta[name=pm-write-token]').content"),
                         srv.write_token)
        # Text typed into a form before the restart is saved by its button
        # after it: the refused write is retried with the new token.
        b.open("/settings/models?project=demo")
        b.wait("!!document.querySelector('#model-add')")
        b.js("document.querySelector('#model-add').click()")
        b.wait("!!document.querySelector('#mf-name')")
        b.js("document.querySelector('input[name=mf-provider][value=openai-compatible]').click()")
        for sel, text in (("#mf-name", "typed-model"), ("#mf-model_id", "gpt-typed"),
                          ("#mf-base_url", "http://127.0.0.1:9/v1")):
            b.js("document.querySelector('%s').focus()" % sel)
            b.cdp.call("Input.insertText", text=text)
        srv.write_token = "after-restart-" + tok
        b.js("document.querySelector('.mf-actions .primary').click()")
        b.wait("[...document.querySelectorAll('.model-row')].some(r => /typed-model/.test(r.textContent))")
        from pmtool import models
        conn = db.connect(b.db_path)
        self.addCleanup(conn.close)
        self.assertIn("typed-model", [m["name"] for m in models.list_models(conn)])


def _server_on(port):
    """The BoardServer listening on ``port`` (Browser keeps no handle)."""
    import gc
    for o in gc.get_objects():
        if isinstance(o, server.BoardServer) and getattr(o, "port", None) == port:
            return o
    raise AssertionError("no server on port %d" % port)


if __name__ == "__main__":
    sys.exit(unittest.main())
