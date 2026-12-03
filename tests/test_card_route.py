"""The route chip on a card (card-route-chip; pmtool/routes/route_map.py,
pmtool/static/card-route.js, runs.js's runChips and runKey,
css/813-card-route.css; docs/spikes/mixed-model-routing.md 7 and build
task 6).

- ``GET /api/route-map/<project>?host=`` gives every open task's model, why,
  whether it is the project's default, and how it starts (``launch``, as in
  ``pm route --sprint``), for the PM's host unless one is asked for, in a
  fixed number of statements whatever the number of tasks.
- The chip's words and title, from the pure helpers (Node).
- In Chrome (PM_BROWSER_TESTS=1): routed cards show ``gpt-6.2-sol ·
  Codex``, default-routed cards nothing, a task that can't start the failed
  style; the chip follows a Model change on the sheet with one request and
  focus kept; it fits one line at 1024 and stays inside the card at 390,
  light and dark.

Programs are looked up with shutil.which only: the fake ``codex`` here is
a file on PATH that nothing runs.
"""

import collections
import http.client
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

from pmtool import db, server
from tests import board_files
from tests.test_batch_reads import BoardCase, counting, norm
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_route_launch import RouteLaunchCLICase, fake_bin

NODE = shutil.which("node")


def serve(case, dbfile):
    srv = server.BoardServer("127.0.0.1", 0, db_path=dbfile)
    srv.quiet = True
    th = threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True)
    th.start()

    def stop():
        srv.shutdown()
        srv.server_close()
        th.join(5)
    case.addCleanup(stop)
    return srv


def get(srv, path):
    c = http.client.HTTPConnection("127.0.0.1", srv.port, timeout=30)
    c.request("GET", path, headers={"Host": "127.0.0.1:%d" % srv.port})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, json.loads(body or b"null")


class CardRouteMap(RouteLaunchCLICase):
    """The spike's worked example (2.2): opus by default, size L on opus,
    label codex on gpt-6.2-astra, one task on gpt-6.2-sol."""

    def setUp(self):
        super().setUp()
        self.srv = serve(self, self.dbfile)

    def map(self, query=""):
        status, body = get(self.srv, "/api/route-map/textkit" + query)
        self.assertEqual(status, 200, body)
        return body

    def test_shape_and_default(self):
        d = self.map("?host=claude-code")
        self.assertEqual((d["project"], d["host"], d["host_from"], d["default_model"]),
                         ("textkit", "claude-code", "query", "opus"))
        t = d["tasks"]
        self.assertEqual(sorted(t), ["big-refactor", "parser-rewrite", "reading-time", "top-words"])
        self.assertEqual(sorted(t["parser-rewrite"]), ["by", "default", "launch", "model", "why"])
        self.assertEqual({s: (r["model"], r["by"], r["default"], r["launch"]["how"], r["launch"]["runner"])
                          for s, r in t.items()},
                         {"top-words": ("opus", "project", True, "subagent", None),
                          "big-refactor": ("opus", "rule", True, "subagent", None),
                          "reading-time": ("gpt-6.2-astra", "rule", False, "worker_launch", "codex"),
                          "parser-rewrite": ("gpt-6.2-sol", "task", False, "worker_launch", "codex")})
        self.assertEqual(t["parser-rewrite"]["why"], "set on this task")
        self.assertEqual(t["parser-rewrite"]["launch"]["command"],
                         "pm worker launch parser-rewrite --brief <file> --json")
        # A done task has no card chip to show.
        self.pm("task", "move", "top-words", "done")
        self.assertNotIn("top-words", self.map()["tasks"])

    def test_host_from_the_pm_else_assumed(self):
        self.assertEqual((self.map()["host"], self.map()["host_from"]), ("claude-code", "assumed"))
        conn = db.connect(self.dbfile)
        try:
            with conn:
                conn.execute("INSERT INTO pm_roles (project, host, session_id, pid, since, how)"
                             " VALUES ('textkit', 'codex', 's1', 1, '2026-12-01T00:00:00Z', 'claim')")
        finally:
            conn.close()
        d = self.map()
        self.assertEqual((d["host"], d["host_from"]), ("codex", "pm"))
        self.assertEqual(d["tasks"]["top-words"]["launch"]["runner"], "claude")
        self.assertEqual(d["tasks"]["parser-rewrite"]["launch"]["how"], "subagent")

    def test_cant_start_and_errors(self):
        os.environ["PATH"] = self.claude_only
        r = self.map("?host=claude-code")["tasks"]["parser-rewrite"]
        self.assertEqual((r["launch"]["how"], r["launch"]["why"]),
                         ("none", "the codex program is not on PATH"))
        self.assertEqual(get(self.srv, "/api/route-map/textkit?host=vim")[0], 400)
        self.assertEqual(get(self.srv, "/api/route-map/nope")[0], 404)


class CardRouteBudget(BoardCase):
    """The route map takes as many statements for 200 tasks as for 50
    (test_batch_reads' rule), and under its budget."""

    def count(self, n):
        self.dbfile = os.path.join(self.tmp, "pm-%d.db" % n)
        os.environ["PM_DB"] = self.dbfile
        self.build(n)
        srv = serve(self, self.dbfile)
        get(srv, "/api/route-map/alpha?host=codex")  # warm
        runs = []
        for _ in range(2):
            with counting() as seen:
                status, body = get(srv, "/api/route-map/alpha?host=codex")
            self.assertEqual(status, 200, body)
            runs.append(list(seen))
        return min(runs, key=len), body

    def test_fixed_number_of_statements(self):
        small, _ = self.count(50)
        big, body = self.count(200)
        self.assertGreater(len(body["tasks"]), 100)
        grew = collections.Counter(norm(s) for s in big)
        grew.subtract(collections.Counter(norm(s) for s in small))
        self.assertEqual(len(big), len(small), "a query per task: %s" % grew.most_common(1))
        self.assertLess(len(big), 15, "\n".join(norm(s) for s in big))


class CardRouteStatic(unittest.TestCase):
    def test_a_feature_of_its_own(self):
        src = board_files.read("card-route.js")
        self.assertLessEqual(len(src.splitlines()), 400)
        self.assertTrue(src.startswith("// PM local board: "))
        self.assertIn('feature({ name: "card-route", order: 785', src)
        self.assertIn("card-route.js", board_files.MODULES)
        runs = board_files.read("runs.js")
        self.assertIn('import { routeChip, routeKey } from "/card-route.js";', runs)
        self.assertIn("var route = routeChip(t);", runs)
        css = board_files.css()
        self.assertIn(".run-chip.route-chip", css)
        self.assertTrue(os.path.exists(os.path.join(board_files.STATIC, "css", "813-card-route.css")))

    @unittest.skipUnless(NODE, "node not found")
    def test_words(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        src = board_files.read("card-route.js")
        body = src[src.index("var RUNNER"):src.index("var maps")] + \
            src[src.index("export function chipShown"):
                src.index("// ------------------------------------------------------------ cards")]
        with open(os.path.join(tmp, "m.mjs"), "w") as f:
            f.write(body)

        def L(how, runner=None, model="gpt-6.2-sol", **kw):
            d = {"how": how, "runner": runner, "model": model, "host_model": None,
                 "command": "pm worker launch x --brief <file> --json" if how == "worker_launch" else None,
                 "why": "w"}
            d.update(kw)
            return d
        cases = {
            "codex": {"model": "gpt-6.2-sol", "by": "task", "why": "set on this task", "default": False,
                      "launch": L("worker_launch", "codex")},
            "claude": {"model": "opus", "by": "rule", "why": "rule 1: size L", "default": False,
                       "launch": L("worker_launch", "claude", "opus",
                                   command="pm worker launch x --runner claude --brief <file> --json")},
            "sub": {"model": "sonnet", "by": "rule", "why": "rule 2: label ux", "default": False,
                    "launch": L("subagent", None, "sonnet", host_model="sonnet")},
            "cant": {"model": "gpt-6.2-sol", "by": "task", "why": "set on this task", "default": False,
                     "launch": L("none", None, why="the codex program is not on PATH")},
            "default": {"model": "opus", "by": "project", "why": "project default", "default": True,
                        "launch": L("subagent", None, "opus", host_model="opus")},
            "default_cant": {"model": "opus", "by": "project", "why": "project default", "default": True,
                             "launch": L("none", None, "opus", why="the claude program is not on PATH")},
            "fallback": {"model": "gpt-6.2-sol", "by": "task", "why": "set on this task", "default": False,
                         "launch": L("worker_launch", "codex", "gpt-6.2-astra", fallback_from="gpt-6.2-sol",
                                     why="gpt-6.2-sol can't start (x); falls back to gpt-6.2-astra "
                                         "(set by you on gpt-6.2-sol)")},
        }
        with open(os.path.join(tmp, "run.mjs"), "w") as f:
            f.write("import * as m from './m.mjs';\nconst c = %s;\n"
                    "const out = {};\nfor (const k in c) { const p = m.chipParts(c[k]);"
                    " out[k] = p && {text: p.model + (p.how ? ' · ' + p.how : ''), cant: p.cant,"
                    " title: p.title, line: m.startLine(p)}; }\n"
                    "console.log(JSON.stringify(out));\n" % json.dumps(cases))
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["codex"], {
            "text": "gpt-6.2-sol · Codex", "cant": False,
            "title": "Routed to gpt-6.2-sol (set on this task); starts with pm worker launch (runner codex)",
            "line": "How it starts: pm worker launch (runner codex)."})
        self.assertEqual(out["claude"]["text"], "opus · Claude")
        self.assertEqual(out["claude"]["title"],
                         "Routed to opus (rule 1: size L); starts with pm worker launch --runner claude")
        self.assertEqual(out["sub"]["text"], "sonnet")
        self.assertEqual(out["sub"]["line"], "How it starts: as the host's own sub-agent (model sonnet).")
        self.assertEqual(out["cant"], {
            "text": "gpt-6.2-sol · can't start", "cant": True,
            "title": "Routed to gpt-6.2-sol (set on this task); can't start: the codex program is not on PATH",
            "line": "Can't start: the codex program is not on PATH."})
        self.assertIsNone(out["default"])
        self.assertEqual(out["default_cant"]["text"], "opus · can't start")
        self.assertEqual(out["fallback"]["text"], "gpt-6.2-astra · Codex")
        self.assertIn("falls back to gpt-6.2-astra", out["fallback"]["title"])
        self.assertIn("--model gpt-6.2-astra", out["fallback"]["line"])


# The cards' chips, their lines and how they fit, in one read.
CHIPS = ("(() => { const out = {}; document.querySelectorAll('.card').forEach(c => {"
         " const r = c.querySelector('.route-chip'); if (!r) return;"
         " const cr = c.getBoundingClientRect(), rr = r.getBoundingClientRect();"
         " const v = r.cloneNode(true); v.querySelectorAll('.sr-only').forEach(n => n.remove());"
         " out[c.dataset.slug] = {text: [...v.querySelectorAll('.route-model, .route-how')]"
         ".map(n => n.textContent.replace(/\\u00a0/g, ' ')).join(' ').replace(/ +/g, ' '),"
         " sr: r.textContent,"
         " failed: r.classList.contains('failed'), title: r.title, h: rr.height,"
         " inside: rr.left >= cr.left - 0.5 && rr.right <= cr.right + 0.5,"
         " model: r.querySelector('.route-model').scrollWidth <= r.querySelector('.route-model').clientWidth + 1,"
         " others: [...c.querySelectorAll('.runs > *')].every(n => { const q = n.getBoundingClientRect();"
         " return q.right <= cr.right + 0.5 && q.left >= cr.left - 0.5; })}; });"
         " return {chips: out, page: document.documentElement.scrollWidth - window.innerWidth}; })()")
VIEWS = ((390, 844), (1024, 768), (1440, 900))


WHO = {}  # which demo task is which, filled by _prepare()


def _prepare(conn):
    from pmtool import model_registry, routing
    for name in ("gpt-6.2-astra", "gpt-6.2-sol"):
        model_registry.add(conn, name, provider="openai", runner="codex", model_id=name,
                           options={"sandbox": "none"})
    model_registry.add(conn, "opus-cli", provider="anthropic", runner="claude", model_id="opus")
    routing.add_rule(conn, "demo", "gpt-6.2-astra", labels=["docs"])
    # Open tasks of the active sprint: the board shows that sprint.
    open_ = [t for t in db.list_tasks(conn, "demo") if t["status"] != "done"
             and t["sprint"] == "Board polish"]
    by = {t["slug"]: t for t in open_}
    plain = [t["slug"] for t in open_ if "docs" not in t["labels"]]
    db.update_task(conn, "demo", plain[0], model="gpt-6.2-sol")
    db.update_task(conn, "demo", plain[1], model="opus-cli")  # its claude program is missing
    db.update_task(conn, "demo", plain[2], model="sonnet")    # the host's own sub-agent
    WHO.update(sol=plain[0], cant=plain[1], sub=plain[2], free=plain[3],
               free_priority=by[plain[3]]["priority"],
               docs=[s for s in by if "docs" in by[s]["labels"]])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class CardRouteInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        bins = fake_bin(os.path.join(tmp, "bin"), "codex")
        # A fake codex and no claude on PATH (Chrome is found by its path).
        env = mock.patch.dict(os.environ, {"PATH": os.pathsep.join([bins, "/usr/bin", "/bin"])})
        env.start()
        cls.addClassCleanup(env.stop)
        os.environ.pop("PM_CODEX_BIN", None)
        os.environ.pop("PM_CLAUDE_BIN", None)
        cls.b = Browser(cls, n_tasks=16, prepare=_prepare)
        cls.who = dict(WHO)

    def scheme(self, s):
        self.b.cdp.call("Emulation.setEmulatedMedia", features=[{"name": "prefers-color-scheme", "value": s}])

    def chips(self):
        return self.b.js(CHIPS)

    def open_board(self):
        b = self.b
        b.open("/?project=demo")
        b.wait("!!document.querySelector('.route-chip')", timeout=10)

    def test_chips_at_each_width_and_scheme(self):
        b, who = self.b, self.who
        for w, h in VIEWS:
            for s in ("light", "dark"):
                with self.subTest(width=w, scheme=s):
                    b.size(w, h, touch=w == 390)
                    self.scheme(s)
                    self.open_board()
                    if w == 390:
                        # One lane at a time: the Review lane holds a run chip
                        # and two route chips.
                        b.js("document.querySelector('.lane-tab.review').click(), 1")
                        b.wait("(() => { const r = document.querySelector('.route-chip.failed');"
                               " if (!r) return false; const q = r.getBoundingClientRect();"
                               " return q.width > 0 && q.left >= 0 && q.right <= innerWidth; })()")
                        time.sleep(0.3)  # the lane's scroll settles
                    st = self.chips()
                    chips = st["chips"]
                    self.assertLessEqual(st["page"], 0, st)
                    self.assertEqual(chips[who["sol"]]["text"], "gpt-6.2-sol · Codex")
                    self.assertFalse(chips[who["sol"]]["failed"])
                    self.assertEqual(chips[who["sol"]]["title"], "Routed to gpt-6.2-sol (set on this task); "
                                     "starts with pm worker launch (runner codex)")
                    self.assertEqual(chips[who["cant"]]["text"], "opus-cli · can't start")
                    self.assertTrue(chips[who["cant"]]["failed"])
                    self.assertEqual(chips[who["cant"]]["title"], "Routed to opus-cli (set on this task); "
                                     "can't start: the claude program is not on PATH")
                    self.assertEqual(chips[who["sub"]]["text"], "sonnet")
                    for slug in who["docs"]:
                        if slug in chips:
                            self.assertEqual(chips[slug]["text"], "gpt-6.2-astra · Codex")
                    # Default-routed cards: nothing new.
                    self.assertNotIn(who["free"], chips)
                    self.assertEqual(set(chips) - set([who["sol"], who["cant"], who["sub"]] + who["docs"]),
                                     set())
                    for slug, c in chips.items():
                        if not c["h"]:
                            continue  # in a lane the phone doesn't show
                        self.assertTrue(c["inside"], (slug, c))
                        self.assertTrue(c["others"], (slug, c))
                    if w >= 1024:
                        self.assertLessEqual(chips[who["sol"]]["h"], 20, chips[who["sol"]])
                        self.assertTrue(chips[who["sol"]]["model"], chips[who["sol"]])
                    b.shot("card-route-%d-%s" % (w, s))

    def test_follows_the_sheet_model_with_one_request_and_focus_kept(self):
        b, who = self.b, self.who
        b.size(1440, 900)
        self.scheme("light")
        self.open_board()
        self.assertNotIn(who["free"], self.chips()["chips"])
        # Count the route-map requests from here on.
        b.js("(() => { window.__rm = 0; const f = window.fetch; window.fetch = function (u) {"
             " if (/route-map/.test(String(u))) window.__rm++; return f.apply(this, arguments); }; return 1; })()")
        b.js("document.querySelector('.card[data-slug=\"%s\"] .card-title').click(), 1" % who["free"])
        b.wait("!!document.getElementById('detail-model') && document.getElementById('detail-model').options.length > 2")
        b.js("(() => { const s = document.getElementById('detail-model'); s.focus();"
             " s.value = 'gpt-6.2-sol'; s.dispatchEvent(new Event('change', {bubbles: true})); return 1; })()")
        b.wait("!!document.querySelector('.card[data-slug=\"%s\"] .route-chip')" % who["free"], timeout=10)
        self.assertEqual(b.js("document.activeElement.id"), "detail-model")
        self.assertEqual(self.chips()["chips"][who["free"]]["text"], "gpt-6.2-sol · Codex")
        b.wait("document.getElementById('detail-route-start').textContent === "
               "'How it starts: pm worker launch (runner codex).'")
        time.sleep(1.5)  # a poll or two: no request per card, no second fetch
        self.assertEqual(b.js("window.__rm"), 1)
        b.shot("card-route-sheet-1440-light")
        # Back to the rules: the chip goes, focus stays.
        b.js("(() => { const s = document.getElementById('detail-model');"
             " s.value = ''; s.dispatchEvent(new Event('change', {bubbles: true})); return 1; })()")
        b.wait("!document.querySelector('.card[data-slug=\"%s\"] .route-chip')" % who["free"], timeout=10)
        self.assertEqual(b.js("document.activeElement.id"), "detail-model")
        self.assertTrue(b.js("document.getElementById('detail-route-start').hidden"))
        b.key("Escape")

    def test_follows_a_rule_without_a_reload(self):
        from pmtool import routing
        b, who = self.b, self.who
        b.size(1440, 900)
        self.scheme("light")
        self.open_board()
        b.js("window.__mark = 1")
        conn = db.connect(b.db_path)
        try:
            routing.add_rule(conn, "demo", "gpt-6.2-sol", priorities=[who["free_priority"]], position=1)
        finally:
            conn.close()
        try:
            b.wait("!!document.querySelector('.card[data-slug=\"%s\"] .route-chip')" % who["free"], timeout=15)
            self.assertEqual(b.js("window.__mark"), 1)  # no reload
        finally:
            conn = db.connect(b.db_path)
            try:
                routing.remove_rule(conn, "demo", 1)
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
