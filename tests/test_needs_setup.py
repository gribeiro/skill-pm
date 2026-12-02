"""Needs you's one item that is not a question (kind ``setup``,
pmtool/squad_setup.py, static/needs-setup.js; docs/needs-you.md, section
1.1): a squad whose type waits for the user's acceptance, or asks for a
tool the user hasn't granted it. Read-only: which squad, why, and the
command to run in a terminal with Copy; it clears by itself once the user
accepted or granted; it can't be answered and isn't a question the PM
asked.

Covered: ``pm status`` (text and ``--json``), ``needs_ask.items``, the
refused answer, archived squads, the statement counts, ``GET /api/needs``
on the board and from a network device, the module as served, a node run
of the row, and the row in Chrome (PM_BROWSER_TESTS=1) at 1440 and 390,
light and dark."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock

from pmtool import db, needs_ask as na, squad_grants, squad_setup, squads
from pmtool import squad_type_use
from tests import board_files
from tests.test_lan import LanCase, SECRET_PROJECT
from tests.test_server import ServerTestCase
from tests.test_squad_type_grants import GrantCase

GRANT = ("Squad api can't start: its type research asks for web access "
         "(WebFetch, WebSearch), which you haven't granted to this squad. "
         "Only you can grant it, in a terminal.")


def conn_for(test):
    c = db.connect()
    test.addCleanup(c.close)
    return c


class NeedsSetupCliTest(GrantCase):
    def setups(self):
        return [i for i in na.items(conn_for(self), "demo")["items"]
                if i["kind"] == "setup"]

    def test_a_missing_grant_shows_then_clears_by_itself(self):
        self.assertNotIn("squad_setup", self.pj("status"))
        self.assertEqual(self.setups(), [])
        self.pm("squad", "update", "api", "--type", "research")
        want = {"squad": "api", "type": "research", "why": "grant",
                "missing": ["web"], "sentence": GRANT,
                "command": "pm squad grant api web"}
        d = self.pj("status")
        self.assertEqual(d["squad_setup"], [want])
        self.assertEqual(d["needs_you"], [])  # tasks only, as before
        self.assertIn("Waiting on you in a terminal: squad api (type "
                      "research: grant web): run `pm squad grant api web`",
                      self.pm("status"))
        self.assertEqual(self.setups(), [{
            "key": "setup:api", "kind": "setup", "project": "demo",
            "since": None, "asker": {"who": "you", "squad": "api",
                                     "label": "Only you, in a terminal"},
            "task": None, "squad": "api", "header": "In a terminal",
            "question": GRANT, "context": "", "questions": [],
            "read_only": True, "command": "pm squad grant api web",
            "why": "grant", "type": "research"}])
        self.as_user("squad", "grant", "api", "web")
        self.assertNotIn("squad_setup", self.pj("status"))
        self.assertEqual(self.setups(), [])
        with mock.patch.dict(os.environ, {"PM_PLUGIN_TRUST": "1"}):
            self.pm("squad", "grant", "api", "web", "--revoke")
        self.assertEqual(len(self.setups()), 1)

    def test_a_type_to_accept_then_changed(self):
        path = self.user_type()
        self.pm("prefs", "set", "squad.api.type", "grant")
        (w,) = self.pj("status")["squad_setup"]
        self.assertEqual((w["why"], w["command"]),
                         ("accept", "pm squad type accept grant"))
        self.assertEqual(w["sentence"], "Squad api can't start: its type "
                         "grant is a file of yours, not pm's, and needs your "
                         "acceptance of that exact file. Read it and accept "
                         "it, in a terminal.")
        self.as_user("squad", "type", "accept", "grant")
        self.assertNotIn("squad_setup", self.pj("status"))
        self.edit(path, "MKCHANGED")
        squad_type_use._CACHE.clear()
        (w,) = self.pj("status")["squad_setup"]
        self.assertEqual((w["why"], w["command"]),
                         ("changed", "pm squad type accept grant"))
        self.assertIn("changed since you accepted it", w["sentence"])
        self.as_user("squad", "type", "accept", "grant")
        self.assertNotIn("squad_setup", self.pj("status"))

    def test_archived_squad_and_build_squads_are_left_out(self):
        self.pm("squad", "add", "docs", "--goal", "Docs", "--type",
                "research")
        self.assertEqual([w["squad"] for w in
                          self.pj("status")["squad_setup"]], ["docs"])
        self.pm("squad", "archive", "docs", "--yes")
        self.assertNotIn("squad_setup", self.pj("status"))
        self.pm("squad", "update", "api", "--type", "writing")
        self.assertNotIn("squad_setup", self.pj("status"))

    def test_it_is_not_an_answer_and_not_the_pms(self):
        self.pm("squad", "update", "api", "--type", "research")
        with self.assertRaises(ValueError) as e:
            na.answer(conn_for(self), "demo", "setup:api",
                      [{"selected": ["Grant"]}])
        self.assertEqual(str(e.exception), "setup:api waits on you in a "
                         "terminal, not on an answer: run `pm squad grant "
                         "api web` yourself")
        self.assertEqual(squad_grants.read(conn_for(self), "demo")[1], {})
        self.assertEqual(na.unread_for_pm(conn_for(self), "demo"), [])

    def test_statements(self):
        seen = []
        c = conn_for(self)
        c.set_trace_callback(seen.append)
        self.assertEqual(squad_setup.waiting(c, "demo"), [])
        self.assertEqual(len(seen), 1)  # no squad names a type
        c.set_trace_callback(None)
        self.pm("squad", "update", "api", "--type", "research")
        seen.clear()
        c.set_trace_callback(seen.append)
        self.assertEqual(len(squad_setup.waiting(c, "demo")), 1)
        self.assertEqual(len(seen), 3)


class NeedsSetupRouteTest(ServerTestCase):
    def setUp(self):
        super().setUp()
        squad_type_use._CACHE.clear()
        conn = db.connect()
        try:
            squads.add_squad(conn, "alpha", "far", goal="Find out")
            squad_type_use.set_type(conn, "alpha", "far", "research")
        finally:
            conn.close()

    def test_listed_refused_and_cleared(self):
        d = self.get("/api/needs?project=alpha")
        (item,) = [i for i in d["items"] if i["kind"] == "setup"]
        self.assertEqual((item["key"], item["command"], item["questions"],
                          item["read_only"]),
                         ("setup:far", "pm squad grant far web", [], True))
        self.assertEqual(d["count"], len(d["items"]))
        resp, data = self.request("POST", "/api/needs/alpha/answer", body={
            "key": "setup:far", "answers": [{"selected": ["x"]}]})
        self.assertEqual(resp.status, 400, data)
        self.assertIn("run `pm squad grant far web` yourself",
                      json.loads(data)["error"])
        conn = db.connect()
        try:
            squad_grants.set_grants(conn, "alpha", "far", ["web"],
                                    "squad_grant", "web")
        finally:
            conn.close()
        d = self.get("/api/needs?project=alpha")
        self.assertEqual([i for i in d["items"] if i["kind"] == "setup"],
                         [])


class NeedsSetupOnTheNetworkTest(LanCase):
    def test_a_network_device_reads_it(self):
        conn = db.connect()
        try:
            squads.add_squad(conn, SECRET_PROJECT, "far", goal="Find out")
            squad_type_use.set_type(conn, SECRET_PROJECT, "far", "research")
        finally:
            conn.close()
        squad_type_use._CACHE.clear()
        resp, data = self.request("GET", "/api/needs?project=" +
                                  SECRET_PROJECT, cookie=self.cookie())
        self.assertEqual(resp.status, 200, data[:200])
        (item,) = [i for i in json.loads(data)["items"]
                   if i["kind"] == "setup"]
        self.assertEqual(item["command"], "pm squad grant far web")


class NeedsSetupStaticTest(unittest.TestCase):
    def test_module_served_small_and_never_writes(self):
        self.assertIn("needs-setup.js", board_files.MODULES)
        js = board_files.read("needs-setup.js")
        self.assertTrue(js.startswith("// PM local board: "))
        self.assertLessEqual(len(js.splitlines()), 400)
        # Nothing on the board accepts or grants: no request at all.
        self.assertNotIn("api(", js)
        self.assertNotRegex(js, r"POST|fetch\(")
        rows = board_files.read("needs-rows.js")
        self.assertIn('import { fillSetup, isSetup, setupLine } from '
                      '"/needs-setup.js";', rows)
        self.assertIn('setup: "In a terminal"', rows)

    def test_stylesheet(self):
        from pmtool import board_assets
        self.assertIn("/css/831-needs-setup.css", board_assets.stylesheets())
        css = board_files.read("css/831-needs-setup.css")
        self.assertNotRegex(css, r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")
        self.assertEqual(css.count("{"), css.count("}"))

    def test_changelog_fragment(self):
        from tests.changelog_entry import entry
        self.assertIn("Needs you lists a squad",
                      entry("type-grants-worker-tools-and-board"))


NODE = shutil.which("node")
RUN = r"""
import { fillSetup, isSetup, setupLine } from "./setup.mjs";
function node(tag, cls, text) {
  return { tag: tag, className: cls || "", textContent: text || "", children: [],
           attrs: {}, dataset: {}, classList: { list: [], add(c) { this.list.push(c); } },
           handlers: {}, append(...k) { this.children.push(...k); },
           setAttribute(k, v) { this.attrs[k] = v; }, removeAttribute(k) { delete this.attrs[k]; },
           addEventListener(k, f) { this.handlers[k] = f; } };
}
globalThis.mk = node;
const item = JSON.parse(process.argv[2]);
const li = node("li"), b = node("button");
b.attrs["aria-haspopup"] = "dialog"; b.attrs["aria-expanded"] = "false";
fillSetup(li, b, item);
function text(n) { return typeof n === "string" ? n : n.textContent + n.children.map(text).join(""); }
const row = li.children[0];
// The click imports /squad-thread.js on demand: wait until it opened the
// thread (a module load can take longer than any fixed pause on a loaded
// machine), at most 30 s.
const opened = new Promise(r => { globalThis.onOpened = r; });
b.handlers.click();
let timer;
await Promise.race([opened, new Promise(r => { timer = setTimeout(r, 30000); })]);
clearTimeout(timer);
console.log(JSON.stringify({ setup: isSetup(item), notSetup: isSetup({ kind: "review" }),
  line: setupLine(item), row: text(row), cls: row.className, li: li.classList.list,
  key: b.dataset.key, attrs: b.attrs, cmd: row.children[1].cmd, opened: globalThis.opened }));
"""
CORE = 'export function el(t, c, x) { return globalThis.mk(t, c, x); }\n'
ACTIONS = ('export function command(t, c) { var n = globalThis.mk("span", '
           '"sq-cmd " + c, ""); n.cmd = t; return n; }\n')
THREAD = ('export function openThread(n, o) { globalThis.opened = '
          '[n, !!o.from]; globalThis.onOpened(); }\n')


@unittest.skipUnless(NODE, "node not found")
class NeedsSetupNodeTest(unittest.TestCase):
    def test_the_row(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        src = board_files.read("needs-setup.js").replace(
            '"/core.js"', '"./core.mjs"').replace(
            '"/squad-lead-actions.js"', '"./actions.mjs"').replace(
            '"/squad-thread.js"', '"./thread.mjs"')
        for name, text in (("setup.mjs", src), ("core.mjs", CORE),
                           ("actions.mjs", ACTIONS), ("thread.mjs", THREAD),
                           ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w") as f:
                f.write(text)
        item = {"key": "setup:far", "kind": "setup", "read_only": True,
                "squad": "far", "question": GRANT.replace("api", "far"),
                "command": "pm squad grant far web"}
        p = subprocess.run([NODE, os.path.join(tmp, "run.mjs"),
                            json.dumps(item)], capture_output=True,
                           text=True, timeout=60, cwd=tmp)
        self.assertEqual(p.returncode, 0, p.stderr)
        got = json.loads(p.stdout)
        self.assertEqual(got["row"], item["question"])
        self.assertEqual(got["cmd"], "pm squad grant far web")
        self.assertEqual(got["line"], item["question"] +
                         " Run: pm squad grant far web")
        self.assertEqual((got["setup"], got["notSetup"]), (True, False))
        self.assertEqual(got["cls"], "needs-line needs-setup")
        self.assertEqual(got["li"], ["needs-setup-row"])
        self.assertEqual((got["key"], got["attrs"]), ("setup:far", {}))
        self.assertEqual(got["opened"], ["far", True])


# ------------------------------------------------------------ Chrome

from tests.test_board_leftovers_3 import BROWSER  # noqa: E402
from tests.test_board_leftovers_4 import Browser  # noqa: E402

P = "demo"


def seed(conn):
    for t in db.list_tasks(conn, P):
        if db.needs_you(t):
            db.update_task(conn, P, t["slug"], status="done")
    squads.add_squad(conn, P, "far", goal="Find out")
    squad_type_use.set_type(conn, P, "far", "research")
    conn.commit()


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class NeedsSetupInChromeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        squad_type_use._CACHE.clear()
        cls.b = Browser(cls, n_tasks=6, prepare=seed)

    def load(self, w, mode):
        b = self.b
        b.size(w, 900)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": mode}])
        b.open("/?project=" + P)
        b.wait("!!document.querySelector('.needs-setup')", 15)
        time.sleep(0.3)
        self.assertFalse(b.js("document.documentElement.scrollWidth > "
                              "innerWidth"), "overflow at %d %s" % (w, mode))
        return b

    def test_1_the_row_at_each_width_and_theme(self):
        for w, mode in ((1440, "light"), (1440, "dark"), (390, "light"),
                        (390, "dark")):
            with self.subTest(width=w, mode=mode):
                b = self.load(w, mode)
                text = b.js("document.querySelector('.needs-setup-row')"
                            ".innerText")
                self.assertIn("Squad far can't start: its type research "
                              "asks for web access", text)
                self.assertIn("pm squad grant far web", text)
                self.assertEqual(b.js("document.querySelectorAll("
                                      "'.needs-setup-row .needs-choice')"
                                      ".length"), 0)
                self.assertEqual(b.js("document.getElementById("
                                      "'needs-count').textContent"), "1")
                copy = b.js("(() => { var r = document.querySelector("
                            "'.needs-setup-row .sq-copy').getBoundingClientRect();"
                            " return [r.width, r.height, r.right <= innerWidth]; })()")
                self.assertGreaterEqual(copy[0], 24)
                self.assertGreaterEqual(copy[1], 24)
                self.assertTrue(copy[2])
                b.shot("needs-setup-%d-%s" % (w, mode))

    def test_2_copy_by_keyboard_then_it_clears_once_granted(self):
        b = self.load(1440, "light")
        b.js("document.querySelector('.needs-setup-row .sq-copy').focus(), 1")
        self.assertEqual(b.js("document.activeElement.getAttribute("
                              "'aria-label')"),
                         "Copy the command pm squad grant far web")
        b.key("Enter")
        b.wait("document.body.innerText.indexOf('pm squad grant far web') "
               ">= 0 && !!document.querySelector('.needs-setup-row')")
        conn = db.connect(self.b.db_path)
        try:
            squad_grants.set_grants(conn, P, "far", ["web"], "squad_grant",
                                    "web")
        finally:
            conn.close()
        b.wait("!document.querySelector('.needs-setup-row')", 20)
        self.assertTrue(re.match(r"^\d*$", b.js(
            "document.getElementById('needs-count').textContent") or ""))
