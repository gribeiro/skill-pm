"""The QA cap (project pref ``qa.budget``) is the user's to change, up or
down, as squad grants are (pmtool/qa.py, "Who changes the cap").

Every write path: ``pm project set --qa-budget`` (refused to an agent, the
PM's host session and the QA lead included, and with no terminal; the user
at a terminal, here ``PM_PLUGIN_TRUST=1`` on the temp database, may),
``pm prefs set|unset qa.budget`` at either scope and ``PUT /api/prefs``
(refused for everyone: the key has its own two ways in), and the board's
own write ``PUT /api/projects/<name>/qa-budget`` (Settings > Project > QA
budget; loopback clients only). The QA lead's launch still reads the cap.

Static and CLI checks always run; the Chrome check needs PM_BROWSER_TESTS=1
(and Chrome); PM_SHOTS_DIR=<dir> keeps its screenshots."""

import json
import os
import time
import unittest
from unittest import mock

from pmtool import db, lan_rules, prefs, qa, routes
from pmtool.routes import HTTPError
from tests import board_files
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

USER = {"PM_PLUGIN_TRUST": "1"}
# The PM's own host session, the QA lead pm started, a worker, other hosts.
AGENTS = {
    "the PM (a Claude Code session)": {"CLAUDECODE": "1"},
    "the QA lead": {"PM_AGENT": "1", "PM_SQUAD": "qa"},
    "a worker": {"PM_AGENT": "1", "PM_WORKER_TASK": "t"},
    "a Codex session": {"CODEX_THREAD_ID": "t"},
    "an Antigravity session": {"ANTIGRAVITY_AGENT": "1"},
}
REFUSED = ("The QA cap (qa.budget) is the user's to change, up or down: it "
           "limits what each run of the QA lead may spend, so no agent "
           "changes it, the PM and the QA lead included")
HOW = ("Ask the user to set it with `pm project set --qa-budget USD` (- "
       "clears it) in a terminal, or on the board (Settings > Project > QA "
       "budget)")
PREFS_REFUSED = ("qa.budget is the QA cap, the user's to change, up or down: "
                 "it is set only with `pm project set --qa-budget USD` (- "
                 "clears it) in a terminal, or on the board (Settings > "
                 "Project > QA budget), by the user; no agent changes it, the "
                 "PM and the QA lead included")


class CapCase(CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("proj")
        self.G = ("--repo", self.repo, "-p", "demo")
        self.ok(*self.G, "project", "set", "--goal", "ship")

    def as_user(self, *argv):
        with mock.patch.dict(os.environ, USER):
            return self.ok(*self.G, *argv)

    def cap(self):
        conn = db.connect()
        try:
            return qa.budget(conn, "demo"), conn.execute(
                "SELECT COUNT(*) FROM events WHERE kind IN ('pref_set', "
                "'pref_unset')").fetchone()[0]
        finally:
            conn.close()

    def refused(self, env, *argv):
        with mock.patch.dict(os.environ, env):
            _, err = self.pm_fail(*self.G, *argv)
        return " ".join(err.split())


class ProjectSetIsTheUsers(CapCase):
    def test_the_user_at_a_terminal_sets_raises_lowers_and_clears(self):
        self.as_user("project", "set", "--qa-budget", "60")
        self.assertEqual(self.cap()[0], 60.0)
        self.as_user("project", "set", "--qa-budget", "90")
        self.as_user("project", "set", "--qa-budget", "5")
        self.assertEqual(self.cap()[0], 5.0)
        self.as_user("project", "set", "--qa-budget", "-")
        self.assertIsNone(self.cap()[0])

    def test_every_agent_is_refused_up_down_and_clear(self):
        self.as_user("project", "set", "--qa-budget", "60")
        before = self.cap()
        for who, env in AGENTS.items():
            for value in ("1000", "1", "-"):
                with self.subTest(who=who, value=value):
                    # PM_PLUGIN_TRUST=1 never helps an agent.
                    err = self.refused(dict(env, **USER), "project", "set",
                                       "--qa-budget", value, "--goal", "x")
                    self.assertIn(REFUSED, err)
                    self.assertIn(HOW, err)
                    self.assertIn("is set, so an agent", err)
                    self.assertEqual(self.cap(), before)
        # Nothing else in the refused call was written either.
        self.assertEqual(self.j(*self.G, "project", "show")["goal"], "ship")

    def test_no_terminal_is_refused_and_says_why(self):
        err = self.refused({}, "project", "set", "--qa-budget", "60")
        self.assertIn(REFUSED, err)
        self.assertIn("not a terminal", err)
        self.assertIsNone(self.cap()[0])

    def test_other_flags_stay_open_to_agents(self):
        with mock.patch.dict(os.environ, AGENTS["the QA lead"]):
            self.ok(*self.G, "project", "set", "--goal", "new goal")
        self.assertEqual(self.j(*self.G, "project", "show")["goal"],
                         "new goal")


class PrefsNeverWriteIt(CapCase):
    def test_pm_prefs_set_and_unset_refuse_it_at_both_scopes(self):
        self.as_user("project", "set", "--qa-budget", "60")
        before = self.cap()
        whos = dict(AGENTS, **{"the user": USER})
        for who, env in whos.items():
            for argv in (["set", "qa.budget", "500"],
                         ["set", "qa.budget", "500", "--global"],
                         ["unset", "qa.budget"],
                         ["unset", "qa.budget", "--global"]):
                with self.subTest(who=who, argv=argv):
                    err = self.refused(env, "prefs", *argv)
                    self.assertIn(PREFS_REFUSED, err)
                    self.assertEqual(self.cap(), before)

    def test_check_writable(self):
        with self.assertRaises(PermissionError) as e:
            prefs.check_writable("qa.budget")
        self.assertEqual(str(e.exception), PREFS_REFUSED)
        for key in ("qa.enabled", "qa.squad", "qa.budget2"):
            self.assertEqual(prefs.check_writable(key), key)


class CapRoutes(ServerTestCase):
    def put(self, body, project="alpha", status=200, **kw):
        resp, data = self.request("PUT", "/api/projects/%s/qa-budget"
                                  % project, body=body, **kw)
        self.assertEqual(resp.status, status, data)
        return json.loads(data)

    def cap(self):
        conn = db.connect()
        try:
            return qa.budget(conn, "alpha")
        finally:
            conn.close()

    def test_put_api_prefs_refuses_it(self):
        for body in ({"scope": "project", "project": "alpha",
                      "key": "qa.budget", "value": 500},
                     {"scope": "project", "project": "alpha",
                      "key": "qa.budget", "value": None},
                     {"scope": "global", "key": "qa.budget", "value": 500}):
            with self.subTest(body=body):
                resp, data = self.request("PUT", "/api/prefs", body=body)
                self.assertEqual(resp.status, 403, data)
                out = json.loads(data)
                self.assertEqual(out["error"], PREFS_REFUSED)
                self.assertEqual(out.get("field"), "key")
        self.assertIsNone(self.cap())

    def test_the_boards_write_sets_and_clears_it(self):
        self.assertEqual(self.get("/api/projects/alpha/qa-budget"),
                         {"usd": None})
        self.get("/api/projects/nope/qa-budget", status=404)
        self.assertEqual(self.put({"usd": 60}), {"usd": 60.0})
        self.assertEqual(self.put({"usd": 12.5}), {"usd": 12.5})
        rc, text, _ = self.pm("project", "show", "-p", "alpha", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(text)["qa_budget"], 12.5)
        self.assertEqual(self.put({"usd": None}), {"usd": None})
        self.put({"usd": 7})
        self.assertEqual(self.put({"usd": ""}), {"usd": None})
        kinds = [r[0] for r in db.connect().execute(
            "SELECT kind FROM events WHERE kind LIKE 'pref_%' ORDER BY id")]
        self.assertEqual(kinds, ["pref_set", "pref_set", "pref_unset",
                                 "pref_set", "pref_unset"])

    def test_the_qa_leads_launch_reads_what_the_board_saved(self):
        conn = db.connect()
        try:
            qa.configure(conn, "alpha", enabled=True)
        finally:
            conn.close()
        self.put({"usd": 42})
        conn = db.connect()
        try:
            self.assertEqual(qa.lead_budget(conn, "alpha", "qa"), 42.0)
            self.assertIsNone(qa.lead_budget(conn, "alpha", "api"))
        finally:
            conn.close()

    def test_bad_bodies_change_nothing(self):
        self.put({"usd": 30})
        for body in ({}, {"usd": 0}, {"usd": -3}, {"usd": "abc"},
                     {"usd": "60"}, {"usd": True}, {"usd": [5]},
                     {"usd": 1e400}, {"usd": 30, "x": 1}):
            with self.subTest(body=body):
                self.assertIn("error", self.put(body, status=400))
        out = self.put({"usd": 0}, status=400)
        self.assertEqual(out.get("field"), "usd")
        self.assertEqual(out["error"], "The QA budget must be an amount in "
                                       "USD above 0; leave it empty for no "
                                       "cap")
        self.put({"usd": 5}, project="nope", status=404)
        self.put({"usd": 5}, status=403,
                 headers={"Origin": "http://evil.example"})
        self.put({"usd": 5}, status=403,
                 headers={"X-PM-Token": None})
        self.assertEqual(self.cap(), 30.0)

    def test_only_from_this_computer(self):
        from tests.test_lan_rules import FakeReq
        self.assertEqual(
            lan_rules.loopback_only_route("PUT", "projects/<name>/qa-budget"),
            ("PUT", "projects/<name>/qa-budget",
             "the QA budget (the cap on what each QA run spends)"))
        r = [r for r in routes.table() if (r.method, r.path) == (
            "PUT", "projects/<name>/qa-budget")][0]
        r.guard(FakeReq(network=False, addr="127.0.0.1"))
        for req in (FakeReq(network=True, addr="127.0.0.1"),
                    FakeReq(network=False, addr="192.168.1.30")):
            with self.assertRaises(HTTPError) as e:
                r.guard(req)
            self.assertEqual(e.exception.status, 403)
            self.assertIn("The QA budget can only be changed from this "
                          "computer", str(e.exception))


class CapFieldWiring(unittest.TestCase):
    def test_module(self):
        feats = board_files.features()
        self.assertIn("settings-qa-budget", feats)
        js = board_files.read("settings-qa-budget.js")
        self.assertIn('projectRow({ after: "test_cmd"', js)
        self.assertIn('"/qa-budget", { usd: v }', js)
        self.assertNotIn('"/api/prefs', js)   # never the generic write
        self.assertIn('import "/settings-qa.js";', js)
        # Insights at sprint end comes after both QA rows.
        self.assertIn('import "/settings-qa-budget.js";',
                      board_files.read("settings-insights.js"))


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
ID = "set-qa-budget"


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class QABudgetFieldInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.test_board_leftovers_4 import Browser
        cls.b = Browser(cls, n_tasks=10)

    def conn(self):
        c = db.connect(str(self.b.db_path))
        self.addCleanup(c.close)
        return c

    def visit(self, w, scheme="light"):
        b = self.b
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])
        if w == 390:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=390,
                       height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open("/settings/project?project=demo")
        b.wait("(() => { const n = document.getElementById('%s');"
               " return n && !n.disabled; })()" % ID, 15)

    def field(self):
        return self.b.js("""(() => { const n = document.getElementById('%s');
            const w = n.closest('.settings-field');
            return {value: n.value, state: w.querySelector('.settings-state').textContent,
                    error: w.querySelector('.field-error').hidden ? '' : w.querySelector('.field-error').textContent,
                    invalid: n.getAttribute('aria-invalid'),
                    label: n.labels[0].textContent,
                    help: w.querySelector('.settings-help').textContent,
                    before: w.previousElementSibling && w.previousElementSibling.className}; })()""" % ID)

    def type_in(self, text):
        b = self.b
        b.js("(() => { const n = document.getElementById('%s'); n.focus(); n.select(); })()" % ID)
        b.cdp.call("Input.insertText", text=text)

    def state_is(self, text):
        self.b.wait("document.querySelector('.settings-qa-budget .settings-state').textContent"
                    " === %s" % json.dumps(text), 10)

    def test_edit_save_refuse_and_escape(self):
        b = self.b
        self.visit(1440)
        f = self.field()
        self.assertEqual((f["value"], f["label"]), ("", "QA budget"))
        self.assertIn("settings-qa", f["before"])   # right under QA at sprint end
        self.assertIn("Only you can change it", f["help"])
        self.type_in("60")
        b.key("Enter")
        self.state_is("Saved")
        self.assertEqual(qa.budget(self.conn(), "demo"), 60.0)
        # Not above 0: the server's words, nothing saved.
        self.type_in("0")
        b.key("Enter")
        b.wait("!document.querySelector('.settings-qa-budget .field-error').hidden", 10)
        f = self.field()
        self.assertIn("The QA budget must be an amount in USD above 0", f["error"])
        self.assertEqual(f["invalid"], "true")
        self.assertEqual(qa.budget(self.conn(), "demo"), 60.0)
        # Esc puts the saved value back.
        b.key("Escape")
        f = self.field()
        self.assertEqual((f["value"], f["error"], f["invalid"]), ("60", "", None))
        # The user's CLI changes it: a poll brings it in (field not focused).
        b.js("document.activeElement.blur()")
        qa.set_budget(self.conn(), "demo", 25)
        b.wait("document.getElementById('%s').value === '25'" % ID, 20)
        # Empty: no cap.
        self.type_in("")
        b.js("document.getElementById('%s').value = ''" % ID)
        b.key("Enter")
        self.state_is("Saved. No cap.")
        self.assertIsNone(qa.budget(self.conn(), "demo"))

    def test_layout_at_widths_and_schemes(self):
        b = self.b
        for w in (1440, 390):
            for scheme in ("light", "dark"):
                with self.subTest(w=w, scheme=scheme):
                    self.visit(w, scheme)
                    b.js("document.getElementById('%s').scrollIntoView({block: 'center'})" % ID)
                    time.sleep(0.3)
                    over = b.js("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                    self.assertLessEqual(over, 0)
                    box = b.js("""(() => { const r = document.getElementById('%s').getBoundingClientRect();
                        return [r.left, r.right, r.height, innerWidth]; })()""" % ID)
                    self.assertGreaterEqual(box[0], 0)
                    self.assertLessEqual(box[1], box[3])
                    self.assertGreaterEqual(box[2], 24)
                    b.shot("qa-budget-%d-%s" % (w, scheme))


if __name__ == "__main__":
    unittest.main()
