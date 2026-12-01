"""One needs-you rule: db.needs_you / db.is_escalation, every Python caller
(``pm status``, ``pm status --all``, ``pm status --squads``, ``/api/squads``)
and the board's JS mirror (state.js needsYou / isEscalation)."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import cli, db, server, squads
from tests.test_cli import CLITestCase
from tests.test_server import ServerTestCase

# Every status x owner pair, plus the expected (needs_you, is_escalation).
SAMPLES = [{"slug": "%s-%s" % (s, o), "status": s, "owner": o}
           for s in db.STATUSES for o in db.OWNERS]


def expected(t):
    s, o = t["status"], t["owner"]
    if s == "done":
        return (False, False)
    if s == "blocked" and o == "pm":
        return (False, True)
    # In review only when owned by you (needs-you-count-follows-owner-rule):
    # "Merge this?" is asked only then, and every count follows the list.
    return (s == "blocked" or o == "you", False)


class TestSharedRule(unittest.TestCase):
    def test_table(self):
        for t in SAMPLES:
            with self.subTest(task=t["slug"]):
                self.assertEqual((db.needs_you(t), db.is_escalation(t)),
                                 expected(t))

    def test_spelled_out(self):
        def t(status, owner):
            return {"status": status, "owner": owner}
        self.assertTrue(db.is_escalation(t("blocked", "pm")))
        self.assertFalse(db.needs_you(t("blocked", "pm")))
        self.assertTrue(db.needs_you(t("blocked", "you")))
        self.assertTrue(db.needs_you(t("blocked", "worker")))
        self.assertTrue(db.needs_you(t("review", "you")))
        for o in db.OWNERS:
            if o != "you":
                self.assertFalse(db.needs_you(t("review", o)))
            self.assertFalse(db.needs_you(t("done", o)))
            self.assertFalse(db.is_escalation(t("done", o)))

    def test_cli_aliases(self):
        self.assertIs(cli._needs_you, db.needs_you)
        self.assertEqual(cli._NEEDS_YOU_RANK, db.NEEDS_YOU_RANK)


def _read(name):
    with open(os.path.join(server.STATIC_DIR, name), encoding="utf-8") as f:
        return f.read()


class TestJSRank(unittest.TestCase):
    def test_rank_map_equals_python(self):
        m = re.search(r"var RANK = \{([^}]*)\}", _read("needs.js"))
        rank = {k: int(v) for k, v in re.findall(r"(\w+):\s*(\d+)", m.group(1))}
        self.assertEqual(rank, db.NEEDS_YOU_RANK)


NODE = shutil.which("node")
RUN = """
globalThis.document = { getElementById() { return null; } };
globalThis.window = {};
const m = await import("./state.mjs");
const tasks = JSON.parse(process.argv[2]);
console.log(JSON.stringify(tasks.map(t => [m.needsYou(t), m.isEscalation(t)])));
"""


@unittest.skipUnless(NODE, "node is not installed")
class TestJSMirror(unittest.TestCase):
    def test_same_results_as_python(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        for name, text in (("state.mjs", _read("state.js")), ("run.mjs", RUN)):
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs"),
                              json.dumps(SAMPLES)],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr)
        js = [tuple(r) for r in json.loads(res.stdout)]
        py = [(db.needs_you(t), db.is_escalation(t)) for t in SAMPLES]
        self.assertEqual(js, py)


def _seed(conn, project):
    """One task per case, in squad ``api``: esc (blocked/pm), ask
    (blocked/you), wrk (blocked/worker), rev (review/pm: the PM's to merge,
    not yours), yrev (review/you), mine (backlog/you), fin (done/you), todo
    (backlog/pm)."""
    db.upsert_project(conn, project)
    squads.add_squad(conn, project, "api")
    for slug, status, owner in (("esc", "blocked", "pm"),
                                ("ask", "blocked", "you"),
                                ("wrk", "blocked", "worker"),
                                ("rev", "review", "pm"),
                                ("yrev", "review", "you"),
                                ("mine", "backlog", "you"),
                                ("fin", "done", "you"),
                                ("todo", "backlog", "pm")):
        db.add_task(conn, project, slug, slug.title(), squad="api")
        db.update_task(conn, project, slug, status=status, owner=owner)


NEEDS = ["ask", "mine", "wrk", "yrev"]


class TestCallers(CLITestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect(self.dbfile)
        _seed(conn, "p")
        conn.close()

    def test_status_json(self):
        d = self.j("-p", "p", "status")
        self.assertEqual(sorted(t["slug"] for t in d["needs_you"]), NEEDS)
        self.assertEqual([t["slug"] for t in d["escalations"]], ["esc"])
        # Ranked like --all: blocked first, then review, then the rest.
        self.assertEqual([t["status"] for t in d["needs_you"]],
                         ["blocked", "blocked", "review", "backlog"])
        text = self.ok("-p", "p", "status")
        self.assertIn("Escalations (waiting on the PM): esc", text)
        self.assertNotIn("esc", text.split("Needs you: ")[1].splitlines()[0])

    def test_status_all_json(self):
        d = self.j("status", "--all")
        self.assertEqual(sorted(t["slug"] for t in d["needs_you"]), NEEDS)
        self.assertEqual([(t["project"], t["slug"]) for t in d["escalations"]],
                         [("p", "esc")])
        self.assertEqual(d["projects"][0]["needs_you"], 4)

    def test_status_squads_json(self):
        d = self.j("-p", "p", "status", "--squads")
        api = {r["name"]: r for r in d["squads"]}["api"]
        self.assertEqual(sorted(api["needs_you_tasks"]), NEEDS)
        self.assertEqual((api["escalations"], api["escalation_tasks"]),
                         (1, ["esc"]))


class TestApiSquads(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        _seed(conn, "gamma")
        conn.close()

    def test_api_squads(self):
        data = self.get("/api/squads?project=gamma")
        api = {r["name"]: r for r in data["squads"]}["api"]
        self.assertEqual(sorted(api["needs_you_tasks"]), NEEDS)
        self.assertEqual((api["escalations"], api["escalation_tasks"]),
                         (1, ["esc"]))
        one = self.get("/api/squads/gamma/api")["squad"]
        self.assertEqual(sorted(one["needs_you_tasks"]), NEEDS)
        self.assertEqual(one["escalation_tasks"], ["esc"])


if __name__ == "__main__":
    unittest.main()
