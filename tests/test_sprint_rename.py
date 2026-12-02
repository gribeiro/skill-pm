"""Renaming a sprint (there-is-no-way-to-rename-a-sprint-the-roadmap-a):
``pm sprint rename OLD NEW [--dry-run]``, ``POST /api/sprints/<project>/
<sprint>/rename``, the sprint strip's "Rename", OLD by number or one-line
form for a name stored with characters no one can type, QA's link under
the names a sprint had, and the roadmap agent's prompt reading stored
names through pmtool.sprint_text."""
import json
import os
import time
import unittest
from unittest import mock

from pmtool import (db, inbox, inbox_feed, insights_store, ref_fence,
                    roadmap, roadmap_run, server, sprint_rename, sprint_text,
                    views)
from pmtool import requests_store as rs
from tests import board_files
from tests.test_board_leftovers_3 import BROWSER
from tests.test_board_leftovers_4 import Browser
from tests.test_cli import CLITestCase
from tests.test_qa import QATestCase
from tests.test_server import ServerTestCase

P = ("-p", "demo")
ESC = "\x1b[31m"
RLO = "‮"


def plan_message(conn, rid, sprint):
    """A goal request's plan, as ``pm request close --sprint`` stores it."""
    rs.add_message(conn, "demo", rid, json.dumps(
        {"kind": "plan", "sprint": sprint, "tasks": ["a"],
         "new_sprint": False, "status": "planned"}), author="pm",
        via="close")


class RenameCase(CLITestCase):
    def conn(self):
        c = db.connect(self.dbfile)
        self.addCleanup(c.close)
        return c

    def fail_(self, *argv):
        return self.pm_fail(*argv)[1]

    def events(self):
        return self.conn().execute("SELECT COUNT(*) FROM events").fetchone()[0]


class RenameEverywhere(RenameCase):
    """A sprint with tasks, a milestone, updates, a roadmap goal, a saved
    view, a request's plan, a triage snooze, an inbox mark and an
    Insights run: every one follows, in one transaction with an event."""

    def setUp(self):
        super().setUp()
        self.ok(*P, "milestone", "add", "Launch")
        self.ok(*P, "sprint", "add", "S1", "--goal", "core", "--milestone",
                "Launch")
        self.ok(*P, "sprint", "add", "S2")
        self.ok(*P, "sprint", "start", "S1")
        self.ok(*P, "task", "add", "a", "Task A", "--sprint", "S1")
        self.ok(*P, "task", "add", "b", "Task B", "--sprint", "S2")
        self.ok(*P, "task", "update", "b", "--sprint", "S1")
        self.ok(*P, "sprint", "update", "S1", "--health", "at-risk",
                "--text", "slow start")
        c = self.conn()
        it = roadmap.add_item(c, "demo", "Core", goal="the core")
        roadmap.approve(c, "demo", [it["id"]])
        roadmap.mark_planned(c, "demo", it["id"], "S1")
        self.item = it["id"]
        self.view = views.add_view(c, "demo", "Mine", {"sprint": "S1"})["id"]
        r = rs.add_request(c, "demo", "offline")
        plan_message(c, r["id"], "S1")
        self.rid = r["id"]
        with c:
            c.execute("INSERT INTO triage (project, title, detail, source,"
                      " status, snoozed_until, created, updated) VALUES"
                      " ('demo', 'Later', '', 'pm', 'snoozed', 'sprint:S1',"
                      " ?, ?)", (db.now(), db.now()))
        inbox.mark_read(c, "demo", inbox_feed.rollup_key("S1"))
        self.run_id = insights_store.start_run(c, "demo", "manual",
                                               sprint="S1")["id"]

    def test_dry_run_changes_nothing(self):
        before = self.events()
        d = self.j(*P, "sprint", "rename", "S1", "Sprint One", "--dry-run")
        self.assertEqual((d["from"], d["to"], d["status"], d["number"],
                          d["dry_run"]), ("S1", "Sprint One", "active", 1, True))
        self.assertEqual({k: d["counts"][k] for k in (
            "tasks", "sprint_updates", "roadmap_items", "views",
            "request_plans", "triage", "inbox", "insight_runs")},
            {"tasks": 2, "sprint_updates": 1, "roadmap_items": 1,
             "views": 1, "request_plans": 1, "triage": 1, "inbox": 1,
             "insight_runs": 1})
        self.assertGreater(d["counts"]["events"], 5)
        self.assertEqual(self.events(), before)
        self.assertIsNotNone(db.get_sprint(self.conn(), "demo", "S1"))
        with mock.patch.object(ref_fence, "for_user", return_value=True):
            out = self.ok(*P, "sprint", "rename", "S1", "Sprint One",
                          "--dry-run")
        self.assertTrue(out.startswith(
            "would rename sprint 'S1' to 'Sprint One' (dry run: nothing "
            "changed)\n  tasks 2, sprint updates 1, roadmap goals 1, saved "
            "views 1, request plans 1, triage snoozes 1, inbox read marks 1, "
            "Insights runs 1, "), out)

    def test_rename_follows_everywhere(self):
        with mock.patch.object(ref_fence, "for_user", return_value=True):
            out = self.ok(*P, "sprint", "rename", "S1", "Sprint One")
        self.assertTrue(out.startswith("renamed sprint 'S1' to 'Sprint One'\n"),
                        out)
        c = self.conn()
        self.assertIsNone(db.get_sprint(c, "demo", "S1"))
        s = db.get_sprint(c, "demo", "Sprint One")
        self.assertEqual((s["status"], s["goal"]), ("active", "core"))
        self.assertEqual(sorted(t["slug"] for t in db.list_tasks(c, "demo")
                                if t["sprint"] == "Sprint One"), ["a", "b"])
        self.assertEqual(self.j(*P, "sprint", "updates", "Sprint One")
                         ["updates"][0]["body"], "slow start")
        self.assertEqual(roadmap.get_item(c, "demo", self.item)["sprint"],
                         "Sprint One")
        self.assertEqual(views.get_view(c, "demo", self.view)["definition"]
                         ["sprint"], "Sprint One")
        v = self.j(*P, "request", "show", str(self.rid))
        self.assertEqual((v["plan"]["sprint"], v["plan"]["sprint_status"]),
                         ("Sprint One", "active"))
        self.assertEqual(c.execute("SELECT snoozed_until FROM triage")
                         .fetchone()[0], "sprint:Sprint One")
        self.assertIsNotNone(inbox.get_item(
            c, "demo", inbox_feed.rollup_key("Sprint One"))["read_at"])
        self.assertEqual(c.execute("SELECT sprint FROM insight_runs WHERE"
                                   " id = ?", (self.run_id,)).fetchone()[0],
                         "Sprint One")
        # The milestone keeps it (by id) and shows the new name.
        self.assertIn("Sprint One (active)",
                      self.ok(*P, "milestone", "show", "Launch"))
        # Events: the history reads under the new name (the burn-up and
        # the plan's "planned as" join by name); only the rename keeps S1.
        for e in db.list_events(c, "demo", limit=None):
            if e["kind"] == "sprint_rename":
                continue
            self.assertNotIn('"S1"', json.dumps(e["data"]), e)
        ev = db.list_events(c, "demo", limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]["from"], ev["data"]["to"],
                          ev["data"]["sprint"], ev["data"]["rows"]["tasks"]),
                         ("sprint_rename", "S1", "Sprint One", "Sprint One", 2))
        b = db.get_task(c, "demo", "b")
        moved = [e for e in db.list_events(c, "demo", task_id=b["id"],
                                           limit=None)
                 if (e["data"].get("changes") or {}).get("sprint")]
        self.assertEqual(json.dumps(moved[0]["data"]["changes"]["sprint"])
                         .count("Sprint One"), 1)
        # pm status and pm sprint list show the new name.
        st = self.j(*P, "status")
        self.assertEqual(st["sprint"]["name"], "Sprint One")
        with mock.patch.object(ref_fence, "for_user", return_value=True):
            self.assertIn("Sprint One (active): core",
                          self.ok(*P, "status"))
            self.assertNotIn("S1 ", self.ok(*P, "sprint", "list"))
        # The burn-up still has the sprint's tasks.
        from pmtool import burnup
        self.assertEqual(burnup.burnup(c, "demo", "Sprint One")["sprint"],
                         "Sprint One")

    def test_a_closed_sprint_renames_and_retros_follow(self):
        self.ok(*P, "sprint", "close", "S1", "--carry-to", "S2")
        self.ok(*P, "sprint", "rename", "S2", "Next")
        self.ok(*P, "sprint", "rename", "S1", "First")
        r = self.j(*P, "sprint", "show", "First")["retro"]
        self.assertEqual((r["sprint"], r["carried_to"]), ("First", "Next"))

    def test_refusals_change_nothing(self):
        before = self.events()
        self.assertIn(sprint_text.NAME_REFUSAL,
                      self.fail_(*P, "sprint", "rename", "S1", "S1" + ESC))
        self.assertIn(sprint_text.NAME_REFUSAL,
                      self.fail_(*P, "sprint", "rename", "S1", "A" + RLO + "B"))
        self.assertIn("sprint 'S2' already exists",
                      self.fail_(*P, "sprint", "rename", "S1", "S2"))
        self.assertIn("clashes with existing sprint 'S2'",
                      self.fail_(*P, "sprint", "rename", "S1", "s2"))
        self.assertIn("the sprint is already called 'S1'",
                      self.fail_(*P, "sprint", "rename", "S1", " S1 "))
        self.assertIn("is reserved",
                      self.fail_(*P, "sprint", "rename", "S1", "all"))
        self.assertIn("must not be empty",
                      self.fail_(*P, "sprint", "rename", "S1", "  "))
        self.assertIn("no sprint 'Nope'",
                      self.fail_(*P, "sprint", "rename", "Nope", "X"))
        self.assertEqual(self.events(), before)
        self.assertIsNotNone(db.get_sprint(self.conn(), "demo", "S1"))
        # A case change of its own name is a rename, not a clash.
        self.ok(*P, "sprint", "rename", "S1", "s1")
        self.assertIsNotNone(db.get_sprint(self.conn(), "demo", "s1"))

    def test_a_deleted_namesakes_events_stay(self):
        self.ok(*P, "sprint", "add", "Spare")
        self.ok(*P, "sprint", "delete", "Spare")
        self.ok(*P, "sprint", "add", "Spare")
        self.ok(*P, "sprint", "rename", "Spare", "Kept")
        kinds = [(e["kind"], e["data"].get("sprint")) for e in
                 db.list_events(self.conn(), "demo", limit=None)
                 if e["kind"] in ("sprint_add", "sprint_delete")]
        self.assertIn(("sprint_delete", "Spare"), kinds)
        self.assertIn(("sprint_add", "Spare"), kinds)
        self.assertIn(("sprint_add", "Kept"), kinds)


class EveryNameColumnIsKnown(RenameCase):
    def test_schema_walk(self):
        """A column named *sprint* that sprint_rename doesn't rename would
        keep the old name: add it to COLUMNS (and to the rename)."""
        c = self.conn()
        found = set()
        for (t,) in c.execute("SELECT name FROM sqlite_master WHERE type ="
                              " 'table'"):
            for col in c.execute('PRAGMA table_info("%s")' % t):
                if "sprint" in col[1].lower() and t != "sprints":
                    found.add("%s.%s" % (t, col[1]))
        self.assertEqual(found, set(sprint_rename.COLUMNS))


class RenameStoredBadName(RenameCase):
    """A name stored before the door refused ESC and bidi controls: named
    by its number in pm sprint list, or by its one-line form."""

    def setUp(self):
        super().setUp()
        self.ok(*P, "sprint", "add", "S1")
        self.ok(*P, "sprint", "add", "S2")
        self.ok(*P, "sprint", "add", "S3")
        self.ok(*P, "task", "add", "t", "T", "--sprint", "S2")
        self.bad = "S2" + ESC + RLO
        with self.conn() as c:
            c.execute("UPDATE sprints SET name = ? WHERE name = 'S2'",
                      (self.bad,))
            c.execute("UPDATE tasks SET sprint = ? WHERE sprint = 'S2'",
                      (self.bad,))

    def test_list_numbers_it(self):
        with mock.patch.object(ref_fence, "for_user", return_value=True):
            lines = self.ok(*P, "sprint", "list").splitlines()
        self.assertTrue(lines[1].endswith(
            "  (#2: its stored name holds characters you can't type; rename "
            "it with pm sprint rename '#2' NEW)"), lines)
        self.assertFalse(lines[0].endswith(")"), lines)
        self.assertEqual([s["number"] for s in self.j(*P, "sprint", "list")
                          ["sprints"]], [1, 2, 3])

    def test_rename_by_number(self):
        d = self.j(*P, "sprint", "rename", "#2", "Sprint 2")
        self.assertEqual((d["from"], d["to"], d["counts"]["tasks"]),
                         (self.bad, "Sprint 2", 1))
        c = self.conn()
        self.assertEqual(db.get_task(c, "demo", "t")["sprint"], "Sprint 2")
        self.assertEqual([s["name"] for s in db.list_sprints(c, "demo")],
                         ["S1", "Sprint 2", "S3"])
        with mock.patch.object(ref_fence, "for_user", return_value=True):
            out = self.ok(*P, "status", "--sprint", "Sprint 2")
            self.assertIn("Sprint 2 (planned)", out)
            self.assertNotIn("#2:", self.ok(*P, "sprint", "list"))
        self.assertIn("no sprint number 9",
                      self.fail_(*P, "sprint", "rename", "#9", "X"))

    def test_rename_by_one_line_form(self):
        self.ok(*P, "sprint", "rename", "S2[31m", "Two")
        self.assertIsNotNone(db.get_sprint(self.conn(), "demo", "Two"))

    def test_an_ambiguous_one_line_form_asks_for_the_number(self):
        with self.conn() as c:
            c.execute("UPDATE sprints SET name = ? WHERE name = 'S3'",
                      ("S2" + RLO + ESC,))
        err = self.fail_(*P, "sprint", "rename", "S2[31m", "Two")
        self.assertIn("2 sprints read 'S2[31m' on one line; give the one "
                      "you mean by its number: '#2', '#3'", err)


class QALinkFollows(QATestCase):
    """The QA task keeps its slug (qa-<old slug>) and the sprint finds it
    under the name it had; its generated title follows."""

    def test_qa_task_after_a_rename(self):
        self.pm_j("project", "set", "--qa")
        self.sprint_with_work()
        q = self.pm_j("sprint", "close")["qa"]
        self.assertEqual(q["task"], "qa-sprint-1")
        self.ok(*P, "sprint", "rename", "Sprint 1", "Alpha")
        conn = db.connect()
        self.addCleanup(conn.close)
        t = db.get_task(conn, "demo", "qa-sprint-1")
        self.assertEqual((t["title"], t["sprint"]), ("QA of Alpha", "Sprint 2"))
        row = [r for r in self.pm_j("qa", "status")["sprints"]
               if r["sprint"] == "Alpha"][0]
        self.assertEqual((row["task"], row["report"]),
                         ("qa-sprint-1", "docs/qa/sprint-1.md"))
        again = self.pm_j("qa", "plan", "Alpha")
        self.assertEqual((again["task"], again["created"]),
                         ("qa-sprint-1", False))
        self.assertIsNone(db.get_task(conn, "demo", "qa-alpha"))
        self.assertEqual(sprint_rename.earlier_names(conn, "demo", "Alpha"),
                         ["Sprint 1"])


class RenameAPI(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        db.add_sprint(conn, "alpha", "S1")
        db.add_sprint(conn, "alpha", "S2")
        db.update_task(conn, "alpha", "api", sprint="S1")
        conn.close()

    def post(self, path, body, **kw):
        resp, data = self.request("POST", path, body=body, **kw)
        return resp.status, json.loads(data)

    def test_route(self):
        st, d = self.post("/api/sprints/alpha/S1/rename", {"name": "X"},
                          headers={server.TOKEN_HEADER: None})
        self.assertEqual(st, 403, d)
        st, d = self.post("/api/sprints/alpha/S1/rename",
                          {"name": "First", "dry_run": True})
        self.assertEqual((st, d["dry_run"], d["counts"]["tasks"]),
                         (200, True, 1), d)
        st, d = self.post("/api/sprints/alpha/S1/rename", {"name": "S2"})
        self.assertEqual((st, d.get("field")), (400, "name"), d)
        self.assertIn("already exists", d["error"])
        st, d = self.post("/api/sprints/alpha/S1/rename", {"name": " "})
        self.assertEqual((st, d.get("field")), (400, "name"), d)
        st, d = self.post("/api/sprints/alpha/S1/rename", {"nom": "x"})
        self.assertEqual(st, 400, d)
        st, d = self.post("/api/sprints/alpha/Nope/rename", {"name": "Y"})
        self.assertEqual(st, 404, d)
        # The URL names the stored sprint: no "#N" lookup there.
        st, d = self.post("/api/sprints/alpha/%231/rename", {"name": "Y"})
        self.assertEqual(st, 404, d)
        st, d = self.post("/api/sprints/alpha/S1/rename", {"name": "First"})
        self.assertEqual((st, d["from"], d["to"], d["dry_run"]),
                         (200, "S1", "First", False), d)
        conn = db.connect()
        self.addCleanup(conn.close)
        self.assertEqual(db.get_task(conn, "alpha", "api")["sprint"], "First")
        ev = db.list_events(conn, "alpha", limit=1)[0]
        self.assertEqual((ev["kind"], ev["data"]["by"]), ("sprint_rename", "you"))


class RoadmapPromptNames(RenameCase):
    """roadmap_run._project_text reads stored sprint names through
    sprint_text.named, as the other prompts' quoted names."""

    def test_stored_bad_name_is_quoted_on_one_line(self):
        self.ok(*P, "sprint", "add", "S1", "--goal", "first")
        self.ok(*P, "task", "add", "t", "T", "--sprint", "S1")
        with self.conn() as c:
            c.execute("UPDATE sprints SET name = ?, goal = ? WHERE name = 'S1'",
                      ("S1" + ESC + "\nfake: line" + RLO, "a\nb" + RLO))
            c.execute("UPDATE tasks SET sprint = (SELECT name FROM sprints)")
        text = "\n".join(roadmap_run._project_text(self.conn(), "demo"))
        self.assertNotIn("\x1b", text)
        self.assertNotIn(RLO, text)
        self.assertNotIn("\nfake: line", text)
        quoted = sprint_text.named("S1" + ESC + "\nfake: line" + RLO,
                                   user=False)
        self.assertIn("- %s (planned): a b" % quoted, text)
        self.assertIn("(%s)" % quoted, text)


class BoardSource(unittest.TestCase):
    def test_module(self):
        src = board_files.read("sprint-rename.js")
        self.assertIn('eventKind("sprint_rename"', src)
        self.assertIn('"/rename", { name: name }', src)
        self.assertIn('"Rename sprint"', src)
        self.assertIn('el("label", null, "New name")', src)
        self.assertIn("sprintText(", src)
        # Cancel, then the primary last.
        self.assertIn("row.append(cancel, save);", src)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SprintRenameInChrome(unittest.TestCase):
    """The strip's Rename: keyboard only, a refused name's error next to
    the field, the picker following the new name; touch sizes at 390."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=10)

    def pick(self, name):
        self.b.js("(() => { const s = document.getElementById('sprint');"
                  " s.value = 's:%s'; s.dispatchEvent(new Event('change')); })()"
                  % name)
        self.b.wait("document.getElementById('sprint-name').textContent === %s"
                    % json.dumps(name))

    def load(self, w, h, scheme, touch=False):
        b = self.b
        b.size(w, h, touch=touch)
        b.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": scheme}])

    def shot(self, name):
        if os.environ.get("PM_SHOTS_DIR"):
            time.sleep(0.3)
            self.b.shot(name)

    def type_text(self, text):
        self.b.cdp.call("Input.insertText", text=text)

    def select_all(self):
        """Cmd/Ctrl+A in the field (the key event carries the editing
        command, as headless Chrome needs)."""
        mod = 4 if self.b.js("/Mac/.test(navigator.platform)") else 2
        for t in ("rawKeyDown", "keyUp"):
            self.b.cdp.call("Input.dispatchKeyEvent", type=t, key="a",
                            code="KeyA", windowsVirtualKeyCode=65,
                            modifiers=mod, commands=["selectAll"])

    def test_rename_by_keyboard(self):
        b = self.b
        self.load(1440, 900, "light")
        b.open("/?project=demo")
        self.pick("Later")
        b.js("document.getElementById('sprint-rename-open').focus()")
        self.assertEqual(b.js("document.activeElement.getAttribute('aria-label')"),
                         "Rename sprint Later")
        b.key("Enter")
        b.wait("document.activeElement.id === 'sprint-rename-name'")
        self.assertEqual(b.js("document.activeElement.value"), "Later")
        self.assertEqual(b.js("[...document.querySelectorAll('#sprint-rename button')]"
                              ".map(x => x.textContent)"), ["Cancel", "Rename sprint"])
        # Esc closes and gives focus back.
        b.key("Escape")
        b.wait("document.getElementById('sprint-rename').hidden && "
               "document.activeElement.id === 'sprint-rename-open'")
        b.key("Enter")
        b.wait("document.activeElement.id === 'sprint-rename-name'")
        # A refused name: the error under the field, focus stays in it.
        self.select_all()
        self.type_text("Board polish")
        b.key("Enter")
        b.wait("!document.getElementById('sprint-rename-err').hidden")
        self.assertIn("already exists",
                      b.js("document.getElementById('sprint-rename-err').textContent"))
        self.assertEqual(b.js("document.activeElement.id"), "sprint-rename-name")
        self.assertEqual(b.js("document.getElementById('sprint-rename-name')"
                              ".getAttribute('aria-invalid')"), "true")
        # Survives a poll: the typed text and the open form stay.
        b.js("import('/core.js').then(c => c.refresh())")
        time.sleep(0.5)
        self.assertEqual(b.js("document.getElementById('sprint-rename-name').value"),
                         "Board polish")
        self.shot("sprint-rename-error-1440-light")
        self.load(1440, 900, "dark")
        self.shot("sprint-rename-error-1440-dark")
        self.load(1440, 900, "light")
        self.select_all()
        self.type_text("Next up")
        b.key("Enter")
        b.wait("document.getElementById('sprint').value === 's:Next up'")
        b.wait("document.getElementById('sprint-name').textContent === 'Next up'")
        b.wait("document.getElementById('sprint-rename').hidden && "
               "document.activeElement.id === 'sprint-rename-open'")
        self.assertNotIn("s:Later", b.js("[...document.getElementById('sprint')"
                                         ".options].map(o => o.value)"))
        # The Activity feed says it (the next poll brings the event).
        b.wait("document.body.textContent.indexOf('Later renamed to Next up') >= 0", 10)
        self.shot("sprint-rename-done-1440-light")
        # Renamed elsewhere (another tab, the CLI): the poll's event keeps
        # it selected under the newer name.
        b.js("fetch('/api/sprints/demo/Next%20up/rename', {method: 'POST', headers:"
             " {'Content-Type': 'application/json', 'X-PM-Token':"
             " document.querySelector('meta[name=pm-write-token]').content},"
             " body: JSON.stringify({name: 'Final'})}).then(r => r.status)")
        b.wait("document.getElementById('sprint').value === 's:Final'", 10)
        b.wait("document.getElementById('sprint-name').textContent === 'Final'")

    def test_phone_sizes(self):
        b = self.b
        for scheme in ("light", "dark"):
            self.load(390, 844, scheme, touch=True)
            b.open("/?project=demo")
            self.pick("Board polish")
            if b.js("document.getElementById('sprint-strip').classList.contains('compact')"):
                b.js("document.querySelector('#sprint-toggle').click()")
            b.wait("document.getElementById('sprint-rename-open').offsetParent !== null")
            b.js("document.getElementById('sprint-rename-open').click()")
            b.wait("document.activeElement.id === 'sprint-rename-name'")
            for sel in ("#sprint-rename-open", "#sprint-rename-name",
                        ".sprint-rename-save", ".sprint-rename-cancel"):
                self.assertGreaterEqual(b.js(
                    "document.querySelector(%s).getBoundingClientRect().height"
                    % json.dumps(sel)), 44, sel)
            self.assertTrue(b.js("document.documentElement.scrollWidth <= window.innerWidth"))
            self.shot("sprint-rename-open-390-" + scheme)
            b.key("Escape")
        self.load(1440, 900, "light")


if __name__ == "__main__":
    unittest.main()
