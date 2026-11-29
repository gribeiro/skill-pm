"""What the user does about an insight (insights-reactions;
pmtool/insights_reactions.py, insights_reactions_cmd.py,
routes/insights_reactions.py, docs/insights-store.md section 12).

- The done definition: marking an insight wrong writes its section in the
  knowledge base page analyst-corrections and the next (fake) run's
  prompt contains it; a dismissed key raised again without "what
  changed" is refused.
- Acting: a task filed (pm insights act, pm task add --insight-run), a
  convention, a roadmap goal, a setting; each one's follow-up in the read
  shape; undo leaves what was done.
- Who may do what (you, the PM, a worker, the analyst), masking, the API
  and the feed sentences.
"""

import json
import os
from unittest import mock

from pmtool import db, hosts, insights_reactions as ir, insights_store as st
from pmtool import kb, roadmap, text_mask
from tests import board_files
from tests.test_insights_store import SECRET, Base, insight
from tests.test_server import ServerTestCase


class Reactions(Base):
    def setUp(self):
        super().setUp()
        self.run1 = self.done_run(["review-passes-what-qa-fails",
                                   "pm-signals-unread", "merge-flat"])
        self.ids = {i["key"]: i["id"] for i in
                    st.current(self.conn, "demo")["insights"]}

    def page(self):
        return kb.get_entry(self.conn, "demo", ir.CORRECTIONS)

    def fake_run_prompt(self):
        """What a fake analyst run is given: insights-analyst-run puts
        insights_reactions.memory_text in its prompt's fence."""
        r = st.start_run(self.conn, "demo")
        prompt = "Reference data:\n```text\n%s```\n" % ir.memory_text(
            self.conn, "demo")
        return r["id"], prompt


class DoneWhen(Reactions):
    def test_marking_wrong_writes_the_section_and_the_next_run_reads_it(self):
        iid = self.ids["pm-signals-unread"]
        out = self.ok("user", "insights", "wrong", "pm-signals-unread",
                      "The waits are fixed since Sprint 22.")
        self.assertIn("marked wrong insight #%d" % iid, out)
        self.assertIn("analyst-corrections", out)
        e = self.page()
        self.assertEqual((e["kind"], e["title"], e["tags"]),
                         ("page", "Analyst corrections", ["insights"]))
        self.assertTrue(e["body"].startswith(ir.CORRECTIONS_HEAD))
        ins = st.get_insight(self.conn, "demo", iid)
        today = ins["folded"]["at"][:10]
        self.assertIn('## %s: “%s”\n\nKey `pm-signals-unread`, '
                      'insight #%d of run #%d. Marked wrong by the user on '
                      '%s at ' % (today, ins["headline"], iid, self.run1,
                                  today), e["body"])
        self.assertIn("in the user's words:\n\n> The waits are fixed since "
                      "Sprint 22.", e["body"])
        self.assertEqual((ins["state"], ins["folded"]["ref"],
                          ins["folded"]["text"]),
                         ("wrong", ir.CORRECTIONS,
                          "The waits are fixed since Sprint 22."))
        # The next run's prompt carries the section and the key.
        _, prompt = self.fake_run_prompt()
        self.assertIn("> The waits are fixed since Sprint 22.", prompt)
        self.assertIn("Key `pm-signals-unread`, insight #%d" % iid, prompt)
        self.assertIn("- pm-signals-unread: marked wrong on %s" % today,
                      prompt)
        # A second correction appends; undo removes only its own section.
        self.ok("user", "insights", "wrong", "merge-flat",
                "The conflicts went down.\n\nSee Sprint 23.")
        body = self.page()["body"]
        self.assertEqual(body.count("\n## "), 2)
        self.assertIn("> The conflicts went down.\n>\n> See Sprint 23.",
                      body)
        out = self.ok("user", "insights", "undo", "#%d" % iid)
        self.assertIn("shows again", out)
        self.assertIn("Its correction was removed", out)
        body = self.page()["body"]
        self.assertNotIn("pm-signals-unread", body)
        self.assertIn("merge-flat", body)
        self.assertEqual(st.get_insight(self.conn, "demo", iid)["state"],
                         "open")
        self.assertNotIn("pm-signals-unread", ir.memory_text(
            self.conn, "demo"))

    def test_a_dismissed_key_raised_again_without_what_changed_is_refused(
            self):
        out = self.ok("user", "insights", "dismiss", "merge-flat",
                      "Not now: the README fragments land next sprint")
        self.assertIn("won't raise it again", out)
        rid, prompt = self.fake_run_prompt()
        self.assertIn('- merge-flat: dismissed on', prompt)
        self.assertIn('("Not now: the README fragments land next sprint")',
                      prompt)
        err = self.refuse("analyst", "insights", "add", "--data",
                          json.dumps(insight("merge-flat")), run=rid)
        self.assertIn("the user dismissed the conclusion merge-flat on", err)
        self.assertIn('raise it again only with "changed"', err)
        self.assertIn("send it once more", err)
        # With what changed, it is stored, and the page can say so.
        again = insight("merge-flat", changed="Since then {{15 of 35|a2}} "
                        "merges still needed a hand-resolved conflict.")
        self.ok("analyst", "insights", "add", "--data", json.dumps(again),
                run=rid)
        # Another key the user marked wrong is refused the same way.
        self.ok("user", "insights", "wrong", "pm-signals-unread", "Fixed.")
        err = self.refuse("analyst", "insights", "add", "--data",
                          json.dumps(insight("pm-signals-unread")), run=rid)
        self.assertIn("marked wrong the conclusion pm-signals-unread", err)
        self.ok("analyst", "insights", "done", run=rid)
        v = self.j("user", "insights", "show")
        got = {i["key"]: i for i in v["insights"]}
        self.assertEqual(set(got), {"merge-flat"})
        ch = got["merge-flat"]["changed"]
        self.assertEqual(ch["text"], again["changed"])
        self.assertEqual((ch["after"]["insight"], ch["after"]["run"],
                          ch["after"]["state"]),
                         (self.ids["merge-flat"], self.run1, "dismissed"))
        self.assertIn("Raised again after you dismissed it: Since then 15 "
                      "of 35 merges", self.ok("user", "insights", "show"))
        # Raised again and left open, it no longer counts as dismissed.
        self.assertEqual([d["key"] for d in st.dismissed_keys(
            self.conn, "demo")], ["pm-signals-unread"])
        # The store's own add path holds the rule too.
        r = st.start_run(self.conn, "demo")
        with self.assertRaisesRegex(ValueError, "marked wrong the "
                                                "conclusion"):
            st.add_insight(self.conn, "demo", r["id"],
                           insight("pm-signals-unread"))
        # "changed" cites only the insight's receipts.
        with self.assertRaisesRegex(ValueError, "changed cites receipt"):
            st.clean_insight(insight("x", changed="{{3|zz}}"))


class Acting(Reactions):
    def test_file_a_task_from_an_insight(self):
        iid = self.ids["review-passes-what-qa-fails"]
        d = self.j("user", "insights", "act", str(iid), "--dry-run")
        self.assertEqual((d["kind"], d["action"], d["label"]),
                         ("file_task", 0, "File a task"))
        f = d["fields"]
        self.assertEqual((f["slug"], f["title"], f["priority"], f["labels"],
                          f["sprint"]),
                         ("merge-check-runs-qa", "Merge check runs QA", "P1",
                          ["qa"], None))
        self.assertTrue(f["detail"].startswith(
            "What to change. Have the merge check run the QA modules"))
        self.assertIn("Done when: ...", f["detail"])
        self.assertIn("(key review-passes-what-qa-fails, run #%d, insight "
                      "#%d)" % (self.run1, iid), f["detail"])
        out = self.j("user", "insights", "act", str(iid), "--slug",
                     "merge-runs-area-qa")
        self.assertEqual(out["made"], {"kind": "task",
                                       "slug": "merge-runs-area-qa",
                                       "status": "backlog"})
        t = db.get_task(self.conn, "demo", "merge-runs-area-qa")
        self.assertEqual((t["title"], t["priority"]),
                         ("Merge check runs QA", "P1"))
        ev = json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'task_add' AND task_id ="
            " ?", (t["id"],)).fetchone()[0])
        self.assertEqual((ev["insight_run"], ev["insight_key"],
                          ev["insight_id"]),
                         (self.run1, "review-passes-what-qa-fails", iid))
        self.assertNotIn("insight", ev)        # that key is the findings'
        # The follow-up is read now.
        db.update_task(self.conn, "demo", "merge-runs-area-qa",
                       status="in_progress")
        a = st.get_insight(self.conn, "demo", iid)["acted"][0]
        self.assertEqual((a["by"], a["followup"]["status"]),
                         ("you", "in_progress"))
        self.assertIn("filed as merge-runs-area-qa, in progress on",
                      self.ok("user", "insights", "show"))
        # The same action and task twice is refused; nothing is filed.
        self.refuse("user", "insights", "act", str(iid), "1", "--ref",
                    "merge-runs-area-qa")
        # A folded insight takes no action, and the task isn't made.
        self.ok("user", "insights", "dismiss", str(iid), "later")
        err = self.refuse("user", "insights", "act", str(iid), "--slug",
                          "never-made")
        self.assertIn("undo that first", err)
        self.assertIsNone(db.get_task(self.conn, "demo", "never-made"))
        # Undo brings it back and says the task stays.
        out = self.ok("user", "insights", "undo", str(iid))
        self.assertIn("Undo doesn't undo what was done from it: filed as "
                      "merge-runs-area-qa", out)
        self.assertIsNotNone(db.get_task(self.conn, "demo",
                                         "merge-runs-area-qa"))

    def test_pm_task_add_with_insight_run_records_it(self):
        key = "pm-signals-unread"
        iid = self.ids[key]
        out = self.ok("pm", "task", "add", "reader-side-tests",
                      "Reader-side tests", "--insight-run", str(self.run1),
                      "--insight", key)
        self.assertIn("reader-side-tests", out)
        a = st.get_insight(self.conn, "demo", iid)["acted"]
        self.assertEqual([(x["by"], x["ref"], x["action"]) for x in a],
                         [("pm", "reader-side-tests", 0)])
        self.assertIn("the PM filed reader-side-tests from this, backlog",
                      self.ok("user", "insights", "show"))
        ev = json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'insight_reaction'")
            .fetchone()[0])
        self.assertEqual((ev["by"], ev["made"], ev["ref"]),
                         ("pm", "file_task", "reader-side-tests"))
        # The user can file a second task from the same action.
        self.ok("user", "task", "add", "reader-side-2", "Second",
                "--insight-run", str(self.run1), "--insight", key)
        self.assertEqual(len(st.get_insight(self.conn, "demo", iid)
                             ["acted"]), 2)
        # Refusals, before anything is written.
        for who, argv, msg in (
                ("worker", ["--insight", key], "is for you or the PM, and "
                                               "this is a pm worker run"),
                ("user", [], "goes with --insight KEY"),
                ("user", ["--insight", "nope"], "has no insight with key"),
                ("analyst", ["--insight", key], "analyst run")):
            with self.subTest(who=who, argv=argv):
                err = self.refuse(who, "task", "add", "never", "Never",
                                  "--insight-run", str(self.run1), *argv)
                self.assertIn(msg, err)
        self.assertIsNone(db.get_task(self.conn, "demo", "never"))
        self.ok("user", "insights", "wrong", key, "no")
        self.assertIn("undo that first", self.refuse(
            "pm", "task", "add", "never", "Never", "--insight-run",
            str(self.run1), "--insight", key))
        self.assertIsNone(db.get_task(self.conn, "demo", "never"))
        # Findings' --insight is unchanged.
        self.assertIn("finding id", self.refuse(
            "user", "task", "add", "never", "Never", "--insight", key))

    def test_a_convention_a_goal_and_a_setting(self):
        iid = self.ids["merge-flat"]
        out = self.j("user", "insights", "act", str(iid), "2")
        self.assertEqual(out["made"], {"kind": "kb",
                                       "slug": "conv-change-the-method",
                                       "exists": True})
        e = kb.get_entry(self.conn, "demo", "conv-change-the-method")
        self.assertEqual((e["kind"], e["tags"]),
                         ("page", ["convention", "insights"]))
        self.assertIn("From the insight", e["body"])
        self.assertIn("briefs include it from now on", self.ok(
            "user", "insights", "show"))
        # A goal and a setting: the insight's actions as the analyst sent
        # them (a run of their own).
        r = st.start_run(self.conn, "demo")
        st.add_insight(self.conn, "demo", r["id"], insight(
            "goal-and-setting", actions=[
                {"kind": "goal", "title": "Reader-side tests everywhere",
                 "detail": "Every signal tested from its reader"},
                {"kind": "setting", "title": "Turn QA on",
                 "field": "auto_merge", "value": False}]))
        st.finish_run(self.conn, "demo", r["id"])
        gid = st.current(self.conn, "demo")["insights"][0]["id"]
        err = self.refuse("pm", "insights", "act", str(gid), "1")
        self.assertIn("only the user proposes a roadmap goal", err)
        out = self.j("user", "insights", "act", str(gid), "1")
        item = roadmap.get_item(self.conn, "demo", out["made"]["id"])
        self.assertEqual((item["title"], item["proposed_by"], item["state"],
                          out["made"]["state"]),
                         ("Reader-side tests everywhere", "you", "proposed",
                          "proposed"))
        self.assertIn("Every signal tested from its reader", item["goal"])
        self.assertIn("From the insight", item["rationale"])
        out = self.j("pm", "insights", "act", str(gid), "2")
        self.assertEqual(out["made"], {
            "kind": "setting", "name": "auto_merge", "value": True,
            "suggested": False, "set": False, "href": "/settings"})
        db.upsert_project(self.conn, "demo", auto_merge=False)
        a = st.get_insight(self.conn, "demo", gid)["acted"][-1]
        self.assertEqual((a["by"], a["followup"]["set"]), ("pm", True))
        self.assertIn("the PM went to the setting auto_merge", self.ok(
            "user", "insights", "show"))


class Rights(Reactions):
    def test_only_you_dismiss_mark_wrong_and_undo(self):
        key = "merge-flat"
        for who, msg in (("pm", "and this is the PM"),
                         ("worker", "and this is a pm worker run")):
            for argv in (["dismiss", key, "x"], ["wrong", key, "x"]):
                with self.subTest(who=who, argv=argv):
                    err = self.refuse(who, "insights", *argv)
                    self.assertIn("is for you", err)
                    self.assertIn(msg, err)
                    self.assertIn("only the user reacts to an insight", err)
        # The analyst and the product owner run are stopped by pm_gate.
        self.assertIn("analyst run", self.refuse(
            "analyst", "insights", "dismiss", key, "x"))
        self.assertIn("product owner run only proposes", self.refuse(
            "owner", "insights", "wrong", key, "x"))
        self.ok("user", "insights", "dismiss", key, "x")
        self.assertIn("is for you", self.refuse("pm", "insights", "undo",
                                                key))
        self.assertIn("is for you or the PM", self.refuse(
            "worker", "insights", "act", key))
        # Reading what the next run is told: everyone.
        for who in ("user", "pm", "worker"):
            self.assertIn("merge-flat: dismissed", self.ok(
                who, "insights", "memory"))
        # A reason is optional for a dismissal (docs/design/insights-2.md),
        # needed for marking it wrong.
        self.ok("user", "insights", "undo", key)
        self.assertIn("(no reason given)", self.ok(
            "user", "insights", "dismiss", key, " "))
        self.ok("user", "insights", "undo", key)
        self.assertIn("(no reason given)", self.ok(
            "user", "insights", "dismiss", key))
        self.ok("user", "insights", "undo", key)
        self.assertIn("say what is wrong", self.refuse(
            "user", "insights", "wrong", key, ""))
        # Store guards for callers that pass by= directly.
        with self.assertRaises(st.Refused):
            ir.react(self.conn, "demo", self.ids[key], "dismissed", "x",
                     by=st.PM)
        with self.assertRaises(st.Refused):
            ir.act(self.conn, "demo", self.ids[key], 0, by=st.AGENT)

    def test_text_is_kept_for_you_and_masked_for_the_pm(self):
        planted = SECRET % "R"
        iid = self.ids["merge-flat"]
        ir.react(self.conn, "demo", iid, "wrong", "mine " + planted,
                 writer=text_mask.USER)
        self.assertIn("> mine " + planted, self.page()["body"])
        ev = "\n".join(d for (d,) in self.conn.execute(
            "SELECT data FROM events WHERE kind LIKE 'insight_%' OR kind"
            " LIKE 'kb_%'"))
        self.assertNotIn(planted, ev)
        other = self.ids["pm-signals-unread"]
        ir.act(self.conn, "demo", other, 0, by=st.PM, slug="pm-filed",
               detail="leak " + planted)
        t = db.get_task(self.conn, "demo", "pm-filed")
        self.assertNotIn(planted, t["detail"])
        self.assertIn(text_mask.MASK, t["detail"])

    def test_a_removed_corrections_page_comes_back(self):
        self.ok("user", "insights", "wrong", "merge-flat", "one")
        kb.remove_entry(self.conn, "demo", ir.CORRECTIONS,
                        writer=text_mask.USER)
        self.assertIsNone(ir.memory(self.conn, "demo")["corrections"])
        self.ok("user", "insights", "wrong", "pm-signals-unread", "two")
        e = self.page()
        self.assertFalse(e["removed"])
        self.assertIn("> one", e["body"])
        self.assertIn("> two", e["body"])


class Api(ServerTestCase):
    def setUp(self):
        super().setUp()
        conn = db.connect()
        self.addCleanup(conn.close)
        self.conn = conn
        r = st.start_run(conn, "alpha")
        self.iid = st.add_insight(conn, "alpha", r["id"], insight("k"))["id"]
        st.finish_run(conn, "alpha", r["id"])
        self.base = "/api/insights/alpha/%d" % self.iid

    def test_react_and_act(self):
        resp, data = self.request("POST", self.base + "/react",
                                  body={"kind": "wrong"})
        self.assertEqual(resp.status, 400)
        self.assertEqual(json.loads(data)["field"], "text")
        self.assertIn("say what is wrong", json.loads(data)["error"])
        resp, _ = self.request("POST", self.base + "/react",
                               body={"kind": "liked"})
        self.assertEqual(resp.status, 400)
        self.error("POST", self.base + "/react", 400,
                   body={"kind": "wrong", "text": "x", "extra": 1})
        self.error("POST", "/api/insights/alpha/999/react", 404,
                   body={"kind": "undo"})
        out = self.post(self.base + "/react", {"kind": "wrong",
                                               "text": "Not true"})
        self.assertEqual((out["insight"]["state"], out["corrections"]),
                         ("wrong", {"slug": ir.CORRECTIONS, "added": True}))
        e = kb.get_entry(self.conn, "alpha", ir.CORRECTIONS)
        self.assertEqual((e["created_by"]["host"], e["created_by"]["author"]),
                         ("board", "you"))
        resp, data = self.request("POST", self.base + "/react",
                                  body={"kind": "dismissed", "text": "x"})
        self.assertEqual(resp.status, 400)
        self.assertIn("undo that first", json.loads(data)["error"])
        out = self.post(self.base + "/react", {"kind": "undo"})
        self.assertEqual((out["insight"]["state"],
                          out["corrections"]["removed"]), ("open", True))
        # The dialog's draft, then the action with the fields as edited.
        d = self.get(self.base + "/actions/0")
        self.assertEqual((d["kind"], d["fields"]["slug"]),
                         ("file_task", "merge-check-runs-qa"))
        self.error("GET", self.base + "/actions/9", 404)
        resp, data = self.request("POST", self.base + "/actions/0", body={
            "title": "Run the QA modules at merge", "priority": "P0"})
        self.assertEqual(resp.status, 201, data)
        out = json.loads(data)
        self.assertEqual(out["made"], {"kind": "task",
                                       "slug": "merge-check-runs-qa",
                                       "status": "backlog"})
        t = db.get_task(self.conn, "alpha", "merge-check-runs-qa")
        self.assertEqual((t["title"], t["priority"]),
                         ("Run the QA modules at merge", "P0"))
        self.error("POST", self.base + "/actions/0", 400,
                   body={"ref": "merge-check-runs-qa"})
        self.error("POST", self.base + "/actions/0", 404,
                   body={"ref": "no-such-task"})
        self.error("POST", self.base + "/actions/0", 400,
                   body={"nope": 1})
        v = self.get("/api/insights/alpha/current")
        self.assertEqual(v["insights"][0]["acted"][0]["followup"]["slug"],
                         "merge-check-runs-qa")
        src = json.loads(self.conn.execute(
            "SELECT data FROM events WHERE kind = 'task_add' AND task_id ="
            " ?", (t["id"],)).fetchone()[0])
        self.assertEqual((src.get("source"), src["insight_key"]),
                         ("local-board", "k"))


class Feed(Base):
    def test_sentences(self):
        js = board_files.read("insights-store-feed.js")
        self.assertIn('eventKind("insight_reaction", {\n  sentence:', js)
        for words in ('"filed "', '"added the convention "',
                      '"proposed roadmap goal #"', '"brought back "',
                      '" wrong"'):
            self.assertIn(words, js)


if __name__ == "__main__":
    import unittest
    unittest.main()
