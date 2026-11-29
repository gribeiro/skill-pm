"""pm insights act counts an insight's actions from 1 (as people, pm
insights show and docs/insights-store.md do), while the store and the
board's routes keep the 0-based index; and a task can be filed from any
insight, also one that offers no task (small-fixes-s19)."""

import json

from pmtool import db, insights_store as st
from tests.test_insights_store import Base, insight
from tests.test_server import ServerTestCase


def conv_slug(out):
    return out["made"]["slug"]


class ActNumber(Base):
    def setUp(self):
        super().setUp()
        self.run1 = self.done_run(["first", "two-actions"])
        self.ids = {i["key"]: i["id"] for i in
                    st.current(self.conn, "demo")["insights"]}

    def done_one_action(self):
        r = st.start_run(self.conn, "demo")
        st.add_insight(self.conn, "demo", r["id"], insight(
            "conv-only", actions=[{"kind": "convention",
                                   "title": "Write it down"}]))
        st.finish_run(self.conn, "demo", r["id"])
        return r["id"], st.current(self.conn, "demo")["insights"][0]["id"]

    def test_n_counts_from_one(self):
        iid = self.ids["two-actions"]
        show = self.ok("user", "insights", "show")
        self.assertIn("action 1, File a task: Merge check runs QA", show)
        self.assertIn("action 2, Add as a convention: Change the method",
                      show)
        self.assertNotIn("action 0,", show)
        d = self.j("user", "insights", "act", str(iid), "2", "--dry-run")
        self.assertEqual((d["kind"], d["action"], d["number"]),
                         ("convention", 1, 2))
        self.assertIn("(action 2 of insight #%d)" % iid, self.ok(
            "user", "insights", "act", str(iid), "2", "--dry-run"))
        out = self.j("user", "insights", "act", str(iid), "1", "--slug",
                     "first-action")
        self.assertEqual(out["made"]["slug"], "first-action")
        self.assertEqual(out["insight"]["acted"][0]["action"], 0)

    def test_out_of_range_names_the_one_based_range(self):
        run, iid = self.done_one_action()
        err = self.refuse("user", "insights", "act", str(iid), "0")
        self.assertIn("insight #%d has 1 action(s): N must be 1" % iid, err)
        err = self.refuse("user", "insights", "act", str(iid), "2")
        self.assertIn("N must be 1", err)
        self.assertNotIn("0 to", err)
        err = self.refuse("user", "insights", "act",
                          str(self.ids["two-actions"]), "3")
        self.assertIn("has 2 action(s): N must be 1 to 2", err)
        out = self.j("user", "insights", "act", str(iid), "1")
        self.assertEqual(out["made"]["kind"], "kb")

    def test_pm_files_a_task_from_an_insight_offering_none(self):
        run, iid = self.done_one_action()
        out = self.ok("pm", "task", "add", "write-it-down", "Write it down",
                      "--insight-run", str(run), "--insight", "conv-only")
        self.assertIn("write-it-down", out)
        a = st.get_insight(self.conn, "demo", iid)["acted"]
        self.assertEqual([(x["by"], x["ref"], x["action"], x["followup"])
                          for x in a],
                         [("pm", "write-it-down", None,
                           {"kind": "task", "slug": "write-it-down",
                            "status": "backlog"})])
        self.assertIn("the PM filed write-it-down from this, backlog",
                      self.ok("user", "insights", "show"))
        ev = json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'insight_reaction'")
            .fetchone()[0])
        self.assertEqual((ev["by"], ev["made"], ev["action"]),
                         ("pm", "file_task", None))
        # The convention is still there to take.
        out = self.j("user", "insights", "act", str(iid))
        self.assertEqual(out["made"]["kind"], "kb")
        # A second task from it is recorded too.
        self.ok("pm", "task", "add", "write-it-down-2", "Again",
                "--insight-run", str(run), "--insight", "conv-only")
        self.assertEqual([x["ref"] for x in st.get_insight(
            self.conn, "demo", iid)["acted"]],
            ["write-it-down", conv_slug(out), "write-it-down-2"])


class RoutesKeepTheIndex(ServerTestCase):
    def test_route_n_is_the_zero_based_index(self):
        conn = db.connect()
        self.addCleanup(conn.close)
        r = st.start_run(conn, "alpha")
        iid = st.add_insight(conn, "alpha", r["id"], insight("k"))["id"]
        st.finish_run(conn, "alpha", r["id"])
        base = "/api/insights/alpha/%d/actions/" % iid
        d = self.get(base + "0")
        self.assertEqual((d["kind"], d["action"]), ("file_task", 0))
        self.assertEqual(self.get(base + "1")["kind"], "convention")
        self.error("GET", base + "2", 404)
