"""A squad's type on the Squads page (squads-page-type; docs/spikes/
squad-types.md follow-up 7, docs/squad-types.md, docs/design/squads.md
section 19): a quiet tag with the type's name beside each squad's name on
the list (none for ``build``), "Type NAME" in the squad page's lead panel
opening the type as you would accept it (where it comes from, its digest,
what it delivers, how it is reviewed, its Lead, Worker and Done when text,
fetched from the read-only ``squad-types/<name>`` route), and, where
refusals show, why a lead won't start because of its type with the
command you run in a terminal.

- Static: the modules' shape, text only (no innerHTML), the stylesheet,
  the route's place in the table.
- node: squad-type-words.js's badge word, facts and lines for each case.
- The route, in-process: built-ins and the user's types, a built-in's
  path left out, ``build`` always pm's own, masked text, no writes,
  repository and missing checkout handling; a logged-in network device gets the same read
  as other reads, a device with no session gets what it gets for the
  squads read.
- Chrome (PM_BROWSER_TESTS=1), on tests/squads_rows_seed.py's project
  ``types`` (a squad of each built-in type, a type of yours not accepted
  whose text holds tags, quotes and a script element, one changed since
  you accepted it, a research squad without its web grant, a type the
  board can't see): the tags and lines at 1440 and 1024, light and dark;
  the disclosure by keyboard, its text as characters, open through a
  poll, focus kept; no overflow and 44 px targets at 360, 390 and 640.
  PM_SHOTS_DIR=<dir> keeps the screenshots. No real claude is started.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import http.client
from unittest import mock

from pmtool import db, routes, server, squad_type_use, squad_types, squads
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_squads_list_rows import NO_OVERFLOW, ROW, _SeededChrome
from tests.squads_rows_seed import PRESS_DESCRIPTION, PRESS_REASON, init_type_repo

read = board_files.read
NODE = shutil.which("node")
MODULES = ("squad-type.js", "squad-type-words.js")
CSS = "css/878-squad-type.css"


class SquadsPageTypeStaticTest(unittest.TestCase):
    def test_modules(self):
        for name in MODULES:
            with self.subTest(name=name):
                js = read(name)
                self.assertTrue(js.startswith("// PM local board: "), name)
                self.assertLessEqual(len(js.splitlines()), 400, name)
                self.assertIn(name, board_files.MODULES)
                # A type's text is someone else's: text nodes only.
                for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
                    self.assertNotIn(bad, js, name)
        words = read("squad-type-words.js")
        self.assertNotRegex(words, r"(?m)^import ")
        self.assertIsNone(re.search(r"\bdocument\.|\bfetch\(|\bwindow\.", words))
        js = read("squad-type.js")
        self.assertIn('api("GET", "/api/squad-types/" + enc(name) + "?project=" + enc(project))', js)
        self.assertNotIn('api("POST"', js)   # nothing to accept or grant here
        self.assertIn('setAttribute("aria-expanded"', js)
        self.assertIn("import { paintTypeRow } from \"/squad-type.js\";", read("squads.js"))
        self.assertIn("import { paintTypeHead } from \"/squad-type.js\";", read("squad-page-head.js"))

    def test_stylesheet(self):
        from pmtool import board_assets
        self.assertIn("/" + CSS, board_assets.stylesheets())
        self.assertLess(int(CSS.split("/")[1][:3]), 900)
        css = read(CSS)
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b")
        self.assertNotRegex(css, r"rgba?\(|hsla?\(")
        self.assertNotRegex(css, r"font-size:\s*\d")
        self.assertEqual(css.count("{"), css.count("}"))
        touch = css[css.index("@media (pointer: coarse), (max-width: 640px)"):]
        self.assertIn(".sq-type-btn { min-height: 44px; }", touch)

    def test_route_is_a_read(self):
        r = routes.find("GET", "squad-types/<name>")
        self.assertIsNone(r.guard)
        self.assertEqual([x for x in routes.table() if x.path.startswith("squad-types")], [r])
        with open(os.path.join(os.path.dirname(squad_types.__file__), "routes", "squad_type_text.py"),
                  encoding="utf-8") as f:
            src = f.read()
        self.assertNotIn("/api/", src.split('"""')[1])   # no route path in its docstring
        for write in ("accept(", "set_grants(", "set_pref(", "INSERT", "UPDATE", "DELETE"):
            self.assertNotIn(write, src)


# ---------------------------------------------------------------- node

RUN = r"""
import * as w from "./squad-type-words.mjs";
const cases = JSON.parse(process.argv[2]);
const out = {};
for (const [k, t] of Object.entries(cases)) {
  out[k] = { badge: w.badgeWord(t), notes: w.notes(k, t), facts: w.facts(t, null) };
}
out.short = [w.shortDigest("sha256:" + "ab".repeat(32)), w.shortDigest(""), w.shortDigest("sha256:abc")];
out.list = [w.listWords([]), w.listWords(["a"]), w.listWords(["a", "b"]), w.listWords(["a", "b", "c"])];
console.log(JSON.stringify(out));
"""

D1, D2 = "sha256:" + "1" * 64, "sha256:" + "2" * 64


def typ(name, origin="built-in", state="built in", needed=(), granted=(), usable=True, problem=None,
        digest=D1, accepted=None, default=False, **kw):
    t = {"name": name, "origin": origin, "built_in": origin == "built-in", "path": None, "digest": digest,
         "description": "d", "delivers": "document", "review": ["checklist", "agent"], "check": None,
         "needs": list(needed), "scope": [], "template": None, "default": default, "usable": usable,
         "problem": problem,
         "acceptance": {"state": state, "digest": digest, "accepted_digest": accepted} if state else None,
         "grants": {"needed": list(needed), "granted": list(granted),
                    "missing": [n for n in needed if n not in granted],
                    "adds": ["WebFetch", "WebSearch"] if "web" in granted and "web" in needed else []}}
    t.update(kw)
    return t


CASES = {
    "app": typ("build", default=True),
    "check": typ("qa", review=["tests", "checklist"], delivers="branch"),
    "survey": typ("research", needed=["web"], granted=["web"]),
    "web": typ("research", needed=["web"]),
    "party": typ("event", "user", "not accepted", usable=False, problem="not accepted",
                 path="/home/u/.skillpm/templates/squads/event.md"),
    "pitch": typ("proposal", "user", "changed", usable=False, problem="changed", accepted=D2),
    "handbook": typ("handbook", None, None, usable=False, digest=None, built_in=None,
                    problem="no squad type handbook; types: build, qa"),
    "unknown": typ("writing", None, None, usable=None, digest=None, built_in=None,
                   problem="The board can't check squad type writing without this project's checkout."),
    "broken": typ("odd", None, None, usable=False, digest=None, built_in=None,
                  problem="/x/odd.md, line 3: an unknown key. pm won't use it until the file is fixed or removed"),
}


@unittest.skipUnless(NODE, "node is not installed")
class SquadTypeWordsTest(unittest.TestCase):
    """squad-type-words.js in node."""

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.mkdtemp()
        cls.addClassCleanup(shutil.rmtree, tmp, True)
        for name, text in (("squad-type-words.mjs", read("squad-type-words.js")), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"), json.dumps(CASES)], cwd=tmp,
                             capture_output=True, text=True, timeout=60)
        if res.returncode:
            raise AssertionError(res.stderr)
        cls.out = json.loads(res.stdout)

    def test_badge_is_the_name_but_build(self):
        got = {k: v["badge"] for k, v in self.out.items() if isinstance(v, dict)}
        self.assertEqual(got, {"app": "", "check": "qa", "survey": "research", "web": "research",
                               "party": "event", "pitch": "proposal", "handbook": "handbook", "broken": "odd",
                               "unknown": "writing"})

    def test_the_three_states_and_their_commands(self):
        n = {k: v["notes"] for k, v in self.out.items() if isinstance(v, dict)}
        for k in ("app", "check", "survey"):
            self.assertEqual(n[k], [], k)
        self.assertEqual([(x["key"], x["bad"], x["fix"]) for x in n["party"]],
                         [("not-accepted", True, "pm squad type accept event")])
        self.assertEqual(n["party"][0]["text"], "The lead won't start or resume: its type event comes from your own "
                                                "file and is not accepted yet. Read it, then accept it in a terminal:")
        self.assertEqual([(x["key"], x["fix"]) for x in n["pitch"]], [("changed", "pm squad type accept proposal")])
        self.assertEqual(n["pitch"][0]["text"], "The lead won't start or resume: its type proposal changed since you "
                                                "accepted it. Read it again, then accept this version in a terminal:")
        self.assertEqual([(x["key"], x["fix"]) for x in n["web"]], [("grant-web", "pm squad grant web web")])
        self.assertEqual(n["web"][0]["text"], "The lead won't start or resume: its type research asks for web "
                                              "access, which you haven't granted to this squad. Grant it in a "
                                              "terminal:")
        self.assertEqual([(x["key"], x["bad"], x["fix"]) for x in n["handbook"]],
                         [("unusable", True, "")])
        self.assertEqual([(x["key"], x["bad"], x["fix"]) for x in n["unknown"]],
                         [("unknown", True, "pm squad type show writing")])
        self.assertIn("without this project's checkout", n["unknown"][0]["text"])
        self.assertEqual([(x["key"], x["bad"], x["fix"]) for x in n["broken"]], [("unusable", True, "")])
        self.assertTrue(n["broken"][0]["text"].endswith("until the file is fixed or removed."))

    def test_facts(self):
        f = {k: {x[0]: x[1:] for x in v["facts"]} for k, v in self.out.items() if isinstance(v, dict)}
        self.assertEqual(f["app"]["From"], ["pm's built-in type", "", ""])
        self.assertEqual(f["app"]["Digest"], [D1, "digest"])
        self.assertEqual(f["app"]["Your acceptance"][0], "Not needed: it ships with pm")
        self.assertEqual(f["check"]["Delivers"][0], "a branch, merged when it passes")
        self.assertEqual(f["check"]["Reviewed by"][0], "the project's tests and its Done when checklist")
        self.assertEqual(f["survey"]["Asks for"][0], "web access (WebFetch, WebSearch): granted to this squad")
        self.assertEqual(f["web"]["Asks for"][0], "web access (WebFetch, WebSearch): not granted to this squad")
        self.assertEqual(f["party"]["From"], ["your own file", "", "/home/u/.skillpm/templates/squads/event.md"])
        self.assertEqual(f["party"]["Your acceptance"][0], "Not accepted yet")
        self.assertEqual(f["pitch"]["Your acceptance"][0],
                         "Changed since you accepted it (you accepted sha256:222222222222…)")
        self.assertEqual(self.out["short"], ["sha256:abababababab…", "", "sha256:abc"])
        self.assertEqual(self.out["list"], ["", "a", "a and b", "a, b and c"])


# ---------------------------------------------------------------- the route

TYPE_TEXT = """---
description: Plans an event <b>bold</b> & "quoted"
delivers: document
review: checklist, user
---
## Lead

Plan it. <script>alert(1)</script> Use KEY to book the hall.

## Worker

Write <em>plans</em>.

## Done when

- A date <i>and</i> a venue.
"""
KEY = "sk-ant-api03-" + "A1b2C3d4E5f6G7h8" * 4


class SquadTypeRouteTest(unittest.TestCase):
    """GET squad-types/<name> on a real server, in this process."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.dbfile = os.path.join(self.tmp, "pm.db")
        env = mock.patch.dict(os.environ, {"PM_DB": self.dbfile, "PM_HOME": os.path.join(self.tmp, "home"),
                                           "PM_NO_PLUGINS": "1"})
        env.start()
        self.addCleanup(env.stop)
        d = squad_types.user_dir()
        os.makedirs(d)
        self.user_file = os.path.join(d, "event.md")
        with open(self.user_file, "w", encoding="utf-8") as f:
            f.write(TYPE_TEXT.replace("KEY", KEY))
        conn = db.connect(self.dbfile)
        db.upsert_project(conn, "alpha")
        db.upsert_project(conn, "detached")
        squads.add_squad(conn, "detached", "press")
        squad_type_use.set_type(conn, "detached", "press", "writing")
        conn.close()
        self.repo = init_type_repo(self.tmp, "alpha")
        self.srv = server.BoardServer("127.0.0.1", 0, db_path=self.dbfile)
        self.srv.repo_hint = str(self.repo)
        self.srv.quiet = True
        th = threading.Thread(target=self.srv.serve_forever, args=(0.05,), daemon=True)
        th.start()
        self.addCleanup(lambda: (self.srv.shutdown(), self.srv.server_close(), th.join(5)))

    def get(self, path):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        self.addCleanup(c.close)
        c.request("GET", path, headers={"Host": "127.0.0.1:%d" % self.srv.port})
        r = c.getresponse()
        return r.status, json.loads(r.read() or b"null")

    def get_type(self, name, project="alpha"):
        return self.get("/api/squad-types/" + name + "?project=" + project)

    def test_repository_override_agrees_with_cli(self):
        pm = os.path.join(os.path.dirname(os.path.dirname(__file__)), "bin", "pm")

        def cli(*args):
            result = subprocess.run([sys.executable, pm, "--json", *args], cwd=self.repo,
                                    check=True, capture_output=True, text=True, timeout=30)
            return json.loads(result.stdout)

        cli("squad", "add", "press", "--scope", "*.txt", "--type", "writing")
        init_type_repo(self.repo.parent, "alpha", override=True)
        cli_type = cli("squad", "show", "press")["type"]
        self.assertIs(cli_type["usable"], False)
        self.assertEqual(cli_type["acceptance"]["state"], "not accepted")
        self.assertEqual(cli_type["origin"], "project")

        status, rows = self.get("/api/squads?project=alpha")
        self.assertEqual(status, 200, rows)
        row = next(r for r in rows["squads"] if r["name"] == "press")
        self.assertEqual(row["type"], cli_type)
        controls = row["lead_controls"]
        self.assertFalse(controls["can_start"])
        self.assertFalse(controls["can_resume"])
        self.assertEqual(controls["type_refusal"]["why"], cli_type["problem"])
        status, detail = self.get("/api/squads/alpha/press")
        self.assertEqual(status, 200, detail)
        self.assertEqual(detail["squad"]["type"], cli_type)

        status, payload = self.get_type("writing")
        self.assertEqual(status, 200, payload)
        t = payload["type"]
        self.assertEqual({k: t[k] for k in ("origin", "digest", "path", "description")},
                         {k: cli_type[k] for k in ("origin", "digest", "path", "description")})
        self.assertEqual(t["description"], PRESS_DESCRIPTION)

    def test_unknown_checkout_does_not_imply_a_builtin(self):
        status, payload = self.get("/api/squads/detached/press")
        self.assertEqual(status, 200, payload)
        row = payload["squad"]
        t = row["type"]
        self.assertIsNone(t["usable"])
        self.assertIsNone(t["origin"])
        self.assertIsNone(t["digest"])
        self.assertFalse(row["lead_controls"]["can_start"])
        self.assertFalse(row["lead_controls"]["can_resume"])
        self.assertEqual(row["lead_controls"]["type_refusal"]["reason"], "type_unknown")
        for path in ("/api/squad-types/writing", "/api/squad-types/writing?project=detached"):
            status, payload = self.get(path)
            self.assertEqual(status, 409, payload)
            self.assertEqual(payload["error"], t["problem"])

    def test_a_built_in(self):
        st, d = self.get_type("research")
        self.assertEqual(st, 200, d)
        t = d["type"]
        self.assertEqual((t["name"], t["origin"], t["built_in"], t["path"]), ("research", "built-in", True, None))
        self.assertEqual(t["needs"], ["web"])
        self.assertTrue(t["lead"].startswith("Each task is one question."))
        self.assertTrue(t["worker"] and t["done_when"].startswith("- "))
        self.assertEqual(t["digest"], squad_types.get("research")["digest"])
        self.assertNotIn("text", t)   # the three sections, not the file twice

    def test_build_is_always_pms_own(self):
        with open(os.path.join(squad_types.user_dir(), "build.md"), "w", encoding="utf-8") as f:
            f.write(TYPE_TEXT)
        st, d = self.get_type("build")
        self.assertEqual((st, d["type"]["origin"], d["type"]["path"]), (200, "built-in", None))

    def test_a_users_type_masked_its_tags_as_they_are(self):
        st, d = self.get_type("event")
        self.assertEqual(st, 200, d)
        t = d["type"]
        self.assertEqual((t["origin"], t["built_in"], t["path"]), ("user", False, self.user_file))
        self.assertNotIn(KEY, json.dumps(d))
        self.assertTrue(t["masked"])
        # The JSON carries the characters; the page puts them in text nodes.
        self.assertIn("<script>alert(1)</script>", t["lead"])
        self.assertEqual(t["description"], 'Plans an event <b>bold</b> & "quoted"')
        with open(self.user_file, "rb") as f:
            self.assertEqual(t["digest"], squad_types.digest(f.read()))

    def test_unknown_broken_and_bad_names(self):
        st, d = self.get_type("nope")
        self.assertEqual(st, 404)
        self.assertIn("no squad type nope", d["error"])
        with open(os.path.join(squad_types.user_dir(), "odd.md"), "w", encoding="utf-8") as f:
            f.write(TYPE_TEXT.replace("review:", "colour: red\nreview:"))
        st, d = self.get_type("odd")
        self.assertEqual(st, 404)
        self.assertIn("won't use it", d["error"])
        for bad in ("Bad", "a%20b", "..", "x" * 60):
            st, d = self.get_type("" + bad)
            self.assertIn(st, (400, 404), bad)
        self.assertEqual(self.get_type("Bad")[0], 400)

    def test_no_write(self):
        conn = db.connect(self.dbfile)
        before = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        prefs = conn.execute("SELECT COUNT(*) FROM prefs").fetchone()[0]
        conn.close()
        with open(self.user_file, "rb") as f:
            raw = f.read()
        mtime = os.stat(self.user_file).st_mtime_ns
        for name in ("event", "research", "nope"):
            self.get_type(name)
        conn = db.connect(self.dbfile)
        self.addCleanup(conn.close)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM events").fetchone()[0], before)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM prefs").fetchone()[0], prefs)
        with open(self.user_file, "rb") as f:
            self.assertEqual(f.read(), raw)
        self.assertEqual(os.stat(self.user_file).st_mtime_ns, mtime)

    def test_writes_are_not_routes_here(self):
        c = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=30)
        self.addCleanup(c.close)
        c.request("POST", "/api/squad-types/event", body=b"{}",
                  headers={"Host": "127.0.0.1:%d" % self.srv.port, "Content-Type": "application/json"})
        r = c.getresponse()
        r.read()
        self.assertIn(r.status, (403, 405))


class SquadTypeRouteNetworkTest(unittest.TestCase):
    """The same read over the network listener (tests/test_lan.py)."""

    def test_a_device_gets_the_same_read_as_other_reads(self):
        from tests.test_lan import LanCase

        class Case(LanCase):
            def runTest(inner):
                pass
        case = Case()
        case.setUp()
        try:
            for path in ("/api/squads?project=" + _lan_project(), "/api/squad-types/build"):
                resp, _ = case.request("GET", path)
                with self.subTest(path=path, session=False):
                    self.assertEqual(resp.status, 401, path)
            c = case.cookie()
            resp, data = case.request("GET", "/api/squad-types/build", cookie=c)
            self.assertEqual(resp.status, 200, data)
            local = http.client.HTTPConnection("127.0.0.1", case.srv.port, timeout=30)
            local.request("GET", "/api/squad-types/build", headers={"Host": "127.0.0.1:%d" % case.srv.port})
            here = local.getresponse()
            self.assertEqual(json.loads(data), json.loads(here.read()))
            local.close()
        finally:
            case.doCleanups()


def _lan_project():
    from tests.test_lan import SECRET_PROJECT
    return SECRET_PROJECT


# ---------------------------------------------------------------- Chrome

TYPED = r"""(n => { const r = document.querySelector('#squads-grid .squad-card[data-squad="' + n + '"]');
  if (!r) return null;
  const tag = r.querySelector('.sq-name .sq-type .sq-type-word');
  return { tag: tag ? tag.textContent : null, word: r.querySelector('.sq-word').textContent,
           notes: [...r.querySelectorAll('.sq-conf > .sq-type-note')].map(p => ({
             key: p.dataset.key, bad: p.classList.contains('sq-bad'),
             text: p.querySelector('span').textContent, cmd: (p.querySelector('code') || {}).textContent || null,
             copy: !!p.querySelector('button.sq-copy') })) }; })(%s)"""

HEADTYPE = r"""(() => { const b = document.getElementById('sq-type-btn'), x = document.getElementById('sq-type-box');
  const p = document.getElementById('sq-head-panel');
  return { shown: !!b && !b.closest('[hidden]'), label: b && b.textContent.replace(/\s+/g, ' ').trim(),
    expanded: b && b.getAttribute('aria-expanded'), open: !!x && !x.hidden,
    box: x && !x.hidden ? x.innerText : null,
    heads: x ? [...x.querySelectorAll('h4')].map(h => h.textContent) : [],
    elements: x ? [...x.querySelectorAll('script, img, b, em, i')].length : 0,
    digest: x && x.querySelector('.sq-type-digest') ? [x.querySelector('.sq-type-digest').textContent,
                                                       x.querySelector('.sq-type-digest').title] : null,
    notes: p ? [...p.querySelectorAll('.sq-conf > .sq-type-note')].map(n => n.dataset.key) : [],
    xss: window.__typeXss === undefined ? null : window.__typeXss,
    focus: document.activeElement && (document.activeElement.id || document.activeElement.className) }; })()"""

WIDE = r"""(() => { const W = window.innerWidth;
  return [...document.querySelectorAll('#squads-view *, #crumb *, #sq-head-panel *')]
    .filter(n => n.getClientRects().length && n.getBoundingClientRect().right > W + 0.5)
    .map(n => n.tagName + '.' + n.className).slice(0, 5); })()"""

# Each shown control's height and whether it is under its own centre.
TARGETS = r"""(async (sel) => { const out = [];
  for (const n of [...document.querySelectorAll(sel)].filter(n => n.getClientRects().length && !n.closest('[hidden]'))) {
    n.scrollIntoView({block: 'center'});
    await new Promise(r => requestAnimationFrame(() => r()));
    const r = n.getBoundingClientRect(), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    out.push({ name: (n.getAttribute('aria-label') || n.textContent).trim(), h: Math.round(r.height),
               hit: !!hit && (hit === n || n.contains(hit)) });
  }
  return out; })(%s)"""

# squad -> (tag on the list, the notes' keys)
WANT = {"app": (None, []), "check": ("qa", []), "looks": ("design", []), "survey": ("research", []),
        "paper": ("writing", []), "party": ("event", ["not-accepted"]), "pitch": ("proposal", ["changed"]),
        "web": ("research", ["grant-web"]), "handbook": ("handbook", ["unusable"])}


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadsPageTypeChromeTest(_SeededChrome):
    def squads_types(self, w=1440, scheme="light", touch=False):
        b = self.b
        b.size(w, 1400, touch)
        b.media(scheme)
        b.open("/squads?project=types")
        b.wait("!!document.querySelector('%s .sq-type-note')" % (ROW % "party"), 15)
        time.sleep(0.2)
        return b

    def page(self, name, w=1440, scheme="light", touch=False):
        b = self.b
        b.size(w, 900, touch)
        b.media(scheme)
        b.open("/squad/%s?project=types" % name)
        b.wait("!!document.getElementById('sq-type-btn') && !document.getElementById('sq-type-btn').closest('[hidden]')",
               15)
        time.sleep(0.2)
        return b

    def head(self):
        return self.b.js(HEADTYPE)

    def press(self, sel, k="Enter"):
        self.b.js("document.querySelector(%s).scrollIntoView({block: 'center'}), "
                  "document.querySelector(%s).focus(), 1" % (json.dumps(sel), json.dumps(sel)))
        self.b.key(k)
        time.sleep(0.3)

    def test_1_list_tags_and_lines(self):
        for w in (1440, 1024):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.squads_types(w, scheme)
                    for name, (tag, keys) in sorted(WANT.items()):
                        v = self.b.js(TYPED % json.dumps(name))
                        self.assertEqual(v["tag"], tag, name)
                        self.assertEqual([n["key"] for n in v["notes"]], keys, name)
                        for n in v["notes"]:
                            if name != "handbook":
                                self.assertTrue(n["cmd"] and n["copy"], (name, n))
                    self.assertTrue(self.b.js(NO_OVERFLOW))
                    self.assertEqual(self.b.js(WIDE), [])
                    self.b.shot("squads-type-list-%d-%s" % (w, scheme))
        v = {n: self.b.js(TYPED % json.dumps(n)) for n in ("party", "pitch", "web", "handbook")}
        self.assertEqual(v["party"]["notes"][0]["cmd"], "pm squad type accept event")
        self.assertIn("is not accepted yet", v["party"]["notes"][0]["text"])
        self.assertEqual(v["pitch"]["notes"][0]["cmd"], "pm squad type accept proposal")
        self.assertIn("changed since you accepted it", v["pitch"]["notes"][0]["text"])
        self.assertEqual(v["web"]["notes"][0]["cmd"], "pm squad grant web web")
        self.assertTrue(v["handbook"]["notes"][0]["bad"])
        # The demo squads are all build: no tag, no line.
        self.squads("demo")
        self.assertEqual(self.b.js("document.querySelectorAll('#squads-grid .sq-type, #squads-grid .sq-type-note')"
                                   ".length"), 0)

    def test_2_disclosure_by_keyboard_text_as_characters(self):
        b = self.page("party")
        h = self.head()
        self.assertEqual((h["shown"], h["label"], h["expanded"], h["open"]), (True, "Type event ▸", "false",
                                                                               False))
        self.assertEqual(h["notes"], ["not-accepted"])
        self.press("#sq-type-btn")
        b.wait("!!document.querySelector('#sq-type-box .sq-type-text')", 10)
        h = self.head()
        self.assertEqual((h["expanded"], h["open"]), ("true", True))
        self.assertEqual(h["heads"], ["Lead", "Worker", "Done when"])
        self.assertEqual(h["elements"], 0)   # no <script>, <img>, <b>, <em>, <i> made from the text
        self.assertIsNone(h["xss"])
        for chars in ("<script>window.__typeXss = 1</script>", '<img src=x onerror="window.__typeXss = 2">',
                      "Say \"hello\" & 'bye'.", "Write <em>plans</em> in Markdown & keep \"quotes\".",
                      "- The plan has a date <i>and</i> a venue.", 'Plans an event <b>bold</b> & "quoted" \'too\'',
                      "your own file", "Not accepted yet", "Delivers", "a document",
                      "its Done when checklist and you"):
            self.assertIn(chars, h["box"], chars)
        self.assertTrue(h["digest"][0].startswith("sha256:") and h["digest"][0].endswith("…"))
        self.assertEqual(len(h["digest"][1]), len("sha256:") + 64)
        self.b.shot("squads-type-open-party-1440-light")
        # A poll keeps it open, and focus on the button.
        self.assertEqual(h["focus"], "sq-type-btn")
        self.refresh()
        time.sleep(1.0)
        h = self.head()
        self.assertEqual((h["open"], h["expanded"], h["focus"]), (True, "true", "sq-type-btn"))
        # Focus on the digest's Copy survives a redraw of the box.
        self.b.js("document.querySelector('#sq-type-box .sq-copy').focus(), 1")
        self.b.js("document.getElementById('sq-type-box').dataset.sig = 'x', 1")
        self.refresh()
        time.sleep(1.0)
        self.assertEqual(self.b.js("document.activeElement.dataset.key"), "sq-type-digest")
        # Enter again closes it.
        self.press("#sq-type-btn")
        h = self.head()
        self.assertEqual((h["open"], h["expanded"]), (False, "false"))

    def test_3_each_squad_page_light_and_dark(self):
        for name, (tag, keys) in sorted(WANT.items()):
            for w, scheme in ((1440, "light"), (1440, "dark"), (1024, "light")):
                with self.subTest(squad=name, w=w, scheme=scheme):
                    self.page(name, w, scheme)
                    h = self.head()
                    self.assertEqual(h["label"], "Type %s ▸" % (tag or "build"), name)
                    self.assertEqual(h["notes"], keys, name)
                    self.press("#sq-type-btn")
                    if name != "handbook":
                        self.b.wait("!!document.querySelector('#sq-type-box .sq-type-text')", 10)
                    h = self.head()
                    self.assertTrue(h["open"], name)
                    if name == "handbook":
                        self.assertIn("The board has no text for this type", h["box"])
                    else:
                        self.assertEqual(h["heads"], ["Lead", "Worker", "Done when"], name)
                    if name == "survey":
                        self.assertIn("granted to this squad", h["box"])
                    if name == "pitch":
                        self.assertIn("Changed since you accepted it", h["box"])
                    self.assertTrue(self.b.js(NO_OVERFLOW), name)
                    self.assertEqual(self.b.js(WIDE), [], name)
                    self.b.shot("squads-type-page-%s-%d-%s" % (name, w, scheme))
                    self.press("#sq-type-btn")

    def test_5_start_refused_by_its_type_is_shown_disabled(self):
        # lead-controls-know-the-type: Start stays in its place, disabled
        # (aria-disabled), described by the type's own line; nothing posts.
        act = r"""(n => { const r = document.querySelector('#squads-grid .squad-card[data-squad="' + n + '"]');
          const a = r.querySelector('.sq-acts > .sq-act'), d = a && a.getAttribute('aria-describedby');
          const line = d ? document.getElementById(d) : null;
          return { label: a && a.textContent, off: a && a.getAttribute('aria-disabled'), title: a && a.title,
                   why: line && line.closest('.squad-card') === r && line.classList.contains('sq-bad')
                        ? line.querySelector('span').textContent : null,
                   lines: r.querySelectorAll('.sq-conf > p').length }; })(%s)"""
        for w, touch in ((1440, False), (1024, False), (390, True)):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.squads_types(w, scheme, touch)
                    for name in ("party", "pitch", "web"):
                        v = self.b.js(act % json.dumps(name))
                        self.assertEqual((v["label"], v["off"]), ("Start", "true"), name)
                        self.assertTrue(v["why"] and v["why"].startswith("The lead won't start or resume: "), v)
                        self.assertIn("Its type stops it", v["title"])
                        self.assertEqual(v["lines"], 1, name)   # the type's line only: no second reason
                    for name in ("survey", "app"):
                        v = self.b.js(act % json.dumps(name))
                        self.assertEqual((v["label"], v["off"], v["why"]), ("Start", None, None), name)
                    self.assertTrue(self.b.js(NO_OVERFLOW), w)
                    self.assertEqual(self.b.js(WIDE), [], w)
                    if w != 1024:
                        self.b.shot("squads-type-refused-list-%d-%s" % (w, scheme))
        # A click (and Enter) posts nothing and says why.
        self.squads_types()
        before = self.board_events()
        self.click(ROW % "web" + " .sq-act")
        self.b.wait("document.getElementById('announcer').textContent.indexOf('Squad web: The lead won') === 0", 5)
        self.press(ROW % "web" + " .sq-act")
        time.sleep(0.5)
        self.assertEqual(self.board_events(), before)
        self.assertFalse(self.b.js("!!document.querySelector('%s .sq-act-note')" % (ROW % "web")))
        # Messages still works.
        self.click(ROW % "web" + " .sq-card-btn")
        self.b.wait("document.getElementById('sq-thread').open", 8)
        self.b.key("Escape")
        self.b.wait("!document.getElementById('sq-thread').open", 5)
        # The squad's page: the head's Start, described by the panel's line.
        for scheme in ("light", "dark"):
            self.page("web", 1440, scheme)
            got = self.b.js("""(() => { const a = document.querySelector('#crumb .sq-act');
              const l = document.getElementById(a.getAttribute('aria-describedby') || '-');
              return [a.textContent, a.getAttribute('aria-disabled'), l && l.closest('#sq-head-panel') ? l.id : null]; })()""")
            self.assertEqual(got, ["Start", "true", "sq-head-type-why"])
            self.assertTrue(self.b.js(NO_OVERFLOW))
            self.b.shot("squads-type-refused-page-web-1440-%s" % scheme)

    def test_repo_override_card_summary_and_disclosure(self):
        for width, height, touch in ((390, 844, True), (1440, 900, False)):
            with self.subTest(width=width):
                b = self.b
                b.size(width, height, touch)
                b.open("/squads?project=override")
                b.wait("!!document.querySelector('%s .sq-type-note')" % (ROW % "press"), 15)
                summary = b.js("document.getElementById('squads-summary').innerText")
                self.assertEqual(summary, "press needs you because " + PRESS_REASON + ".")
                card = b.js(TYPED % json.dumps("press"))
                self.assertIn(PRESS_REASON, card["notes"][0]["text"])
                self.assertEqual(card["notes"][0]["cmd"], "pm squad type accept writing")
                self.assertEqual(b.js("document.querySelector('%s .sq-act').getAttribute('aria-disabled')"
                                      % (ROW % "press")), "true")
                self.assertTrue(b.js(NO_OVERFLOW))
                b.shot("repo-override-squads-%d" % width)

                b.open("/squad/press?project=override")
                b.wait("!!document.querySelector('#sq-type-btn:not([hidden])') && "
                       "!document.querySelector('#sq-type-btn').closest('[hidden]')", 15)
                self.press("#sq-type-btn")
                b.wait("!!document.querySelector('#sq-type-box .sq-type-text')", 10)
                disclosure = self.head()["box"]
                self.assertIn(PRESS_DESCRIPTION, disclosure)
                self.assertIn("the repository's file", disclosure)
                self.assertIn("Not accepted yet", disclosure)
                self.assertTrue(b.js(NO_OVERFLOW))
                b.shot("repo-override-type-%d" % width)

    def board_events(self):
        c = db.connect(self.db_path)
        try:
            return c.execute("SELECT COUNT(*) FROM events WHERE kind = 'squad_board'").fetchone()[0]
        finally:
            c.close()

    def test_4_phone(self):
        for w in (360, 390, 640):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.squads_types(w, scheme, True)
                    self.assertTrue(self.b.js(NO_OVERFLOW), w)
                    self.assertEqual(self.b.js(WIDE), [], w)
                    for t in self.b.js(TARGETS % json.dumps("#squads-grid .sq-type-note button")):
                        self.assertGreaterEqual(t["h"], 44, t)
                        self.assertTrue(t["hit"], t)
                    if w == 390:
                        self.b.shot("squads-type-list-%d-%s" % (w, scheme))
                    for name in ("party", "web", "survey"):
                        self.page(name, w, scheme, True)
                        self.press("#sq-type-btn")
                        if name != "handbook":
                            self.b.wait("!!document.querySelector('#sq-type-box .sq-type-text')", 10)
                        self.assertTrue(self.b.js(NO_OVERFLOW), (name, w))
                        self.assertEqual(self.b.js(WIDE), [], (name, w))
                        for t in self.b.js(TARGETS % json.dumps("#sq-type-btn, #sq-head-panel .sq-type-note button, "
                                                                "#sq-type-box button")):
                            self.assertGreaterEqual(t["h"], 44, (name, w, t))
                            self.assertTrue(t["hit"], (name, w, t))
                        if w == 390:
                            self.b.shot("squads-type-page-%s-%d-%s" % (name, w, scheme))
                        self.press("#sq-type-btn")
