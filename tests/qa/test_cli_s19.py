"""QA Sprint 19 (qa-s19-cli), the CLI side, judged from the reader's side:

* needs-you-simple-ask: asking (``pm task ask``), each built-in question,
  answering by the CLI and by the API of our own ``pm serve``, the task
  state each answer leaves, undo, and delivery to the PM (its ``pm request
  wait`` / ``pm task answers``) and to a squad lead (its own ``pm next``).
* request-wait-restarts-on-new-code: a ``pm request wait`` started from a
  temp git clone of pm follows a real ``git merge`` into that clone (same
  pid, re-executed), then reports what arrives.
* insights-act-counts-from-one: ``pm insights act ID N`` counts from 1.
* roadmap-show-fence-for-agents: every agent role reads ``pm roadmap show``
  and ``pm request show`` with all user/agent text inside the fence (read
  the CommonMark way), the user reads it plain.
* ``pm kb confirm``: rights per role, refusals (nothing written),
  refutation, idempotence.
* the kb how-to-record brief on an "empty" knowledge base, which in a new
  project now holds pm's own ``setup`` page.
* ``pm squad archive`` / ``restore``: rights, the guards (running lead,
  open tasks), hidden by default, history kept, refused until restored.
* ``pm roadmap item move``: states, refusals, dry run, undo, and the PM
  told of the new run order (its ``needs_pm.roadmap_order`` and plan list).

Everything runs in temp worlds (``scripts/qa/s19_cli_lib.py``): temp
PM_DB/PM_HOME/HOME, PM_INSIGHTS_AUTO=0, a scripted fake claude; servers on
port 0 (never 8765) stopped in cleanup; helpers through ``proc_guard``.
Open bugs are expectedFailure naming their slug.
"""

import json
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "scripts", "qa"))

import proc_guard  # noqa: E402
import s18_roadmap_lib as s18r  # noqa: E402
import s19_cli_lib as lib  # noqa: E402

LAYOUT = lib.LAYOUT
BUG_CONFIRM_TWICE = "qa-bug-kb-confirm-twice-adds-duplicate-outcome"


def bug(slug):
    """Mark a test as an open bug (expectedFailure naming its slug)."""
    def deco(f):
        f.__doc__ = (f.__doc__ or "") + " Open bug: %s." % slug
        f.qa_bug = slug
        return unittest.expectedFailure(f)
    return deco


class _W(unittest.TestCase):
    more_squads = ("qa",)

    def setUp(self):
        self.w = lib.World()
        self.addCleanup(self.w.cleanup)
        self.w.setup(more=self.more_squads)

    def user(self, *a, **kw):
        return self.w.user(*a, **kw)

    def pm(self, *a, rc=0, **kw):
        return self.w.as_("pm", *a, rc=rc, **kw)[1]

    def refused(self, role, *a, words=None):
        code, out, err = self.w.as_(role, *a, rc=None)
        self.assertEqual(code, 2, "pm %s as %s: %s%s" % (" ".join(a), role,
                                                          out, err))
        if words:
            self.assertIn(words, err)
        return err


# ---------------------------------------------------------- needs you

class NeedsYouBuiltIn(_W):
    """Each built-in question, answered by the CLI; what the PM reads."""

    def seed(self):
        u = self.user
        u("task", "add", "rev", "Merge the nav")
        u("task", "move", "rev", "review", "--owner", "you", "--branch",
          "pm/rev")
        u("task", "update", "rev", "--notes", "LGTM: 3 files")
        u("task", "add", "plain", "Write the copy")
        u("task", "move", "plain", "review", "--owner", "you")
        u("task", "add", "blk", "Pick the colours")
        u("task", "move", "blk", "blocked", "--owner", "you")
        u("task", "update", "blk", "--notes", "Violet or green?")
        u("task", "add", "mine", "Renew the domain", "--owner", "you")
        u("task", "add", "esc", "api-auth: decide the login flow",
          "--owner", "you", "--detail", "From squad api: password or "
          "magic link?")

    def test_each_question_its_answer_and_the_pm_reads_it(self):
        self.seed()
        u = self.user
        show = {s: u("task", "answer", s) for s in
                ("rev", "plain", "blk", "mine", "esc")}
        for slug, words in (
                ("rev", ["Merge this?", "1  Merge it", "Send it back",
                         "Drop the work"]),
                ("plain", ["Is this done?", "Yes, close it", "Not yet"]),
                ("blk", ["Violet or green?", "Answer it",
                         "Hand it back to the PM"]),
                ("mine", ["This is yours: what next?", "Done", "Keep it"]),
                ("esc", ["Squad api needs a decision", "Hand it back"])):
            for s in words:
                self.assertIn(s, show[slug], slug)
        # Only the user answers.
        self.refused("pm", "task", "answer", "blk", "--choice", "2",
                     words="is the user's")
        # A choice that asks for words is refused without them.
        self.refused("user", "task", "answer", "blk", "--choice", "1")
        self.assertEqual(self.w.tstate("blk"), ("blocked", "you"))
        # Drop the work needs --confirm.
        self.refused("user", "task", "answer", "rev", "--choice", "3",
                     words="--confirm")
        self.assertEqual(self.w.tstate("rev"), ("review", "you"))

        u("task", "answer", "rev", "--choice", "merge it")
        u("task", "answer", "plain", "--choice", "1")
        u("task", "answer", "blk", "--choice", "1", "--text", "Violet")
        u("task", "answer", "esc", "--choice", "Hand it back to the PM")
        u("task", "answer", "mine", "--choice", "Keep it")
        self.assertEqual(
            {s: self.w.tstate(s) for s in ("rev", "plain", "blk", "esc",
                                           "mine")},
            {"rev": ("review", "pm"), "plain": ("done", "you"),
             "blk": ("backlog", "pm"), "esc": ("backlog", "pm"),
             "mine": ("backlog", "you")})
        self.assertIn("Violet", self.w.task("blk")["notes"])

        # The PM's side: its wait exits 0 with each answer, Keep it isn't
        # one; reading them with pm task answers ends the wait's reason.
        code, out, err = self.w.as_("pm", "--json", "request", "wait",
                                    "--timeout", "0", rc=None)
        self.assertEqual(code, 0, err)
        got = {a["task"] for a in json.loads(out)["needs_pm"]["answers"]}
        self.assertTrue({"rev", "blk", "esc"} <= got, got)
        self.assertNotIn("mine", got)
        status = self.pm("status")
        self.assertTrue(status.startswith("Waiting on the PM"), status[:200])
        self.user("task", "answers")          # the user reading marks nothing
        self.assertEqual(self.w.as_("pm", "request", "wait", "--timeout",
                                    "0", rc=None)[0], 0)
        read = self.pm("task", "answers")
        self.assertIn("Violet", read)
        code, out, _ = self.w.as_("pm", "request", "wait", "--timeout", "0",
                                  rc=None)
        self.assertEqual((code, out), (1, ""))
        # Read by the PM: no undo any more.
        err = self.refused("user", "task", "answer", "rev", "--undo")
        self.assertIn("read", err)


class NeedsYouAskApi(_W):
    """pm task ask, answers and undo through our own server's API."""

    def setUp(self):
        super().setUp()
        self.w.serve()

    def answer(self, key, label=None, other="", confirm=False):
        body = {"key": key, "answers": [{"selected": [label] if label
                                         else [], "other": other}]}
        if confirm:
            body["confirm"] = True
        return self.w.api("POST", "/api/needs/demo/answer", body)

    def keys(self):
        s, d = self.w.api("GET", "/api/needs?project=demo")
        self.assertEqual(s, 200)
        return {i["key"]: i for i in d["items"]}

    def test_ask_answer_undo_by_api(self):
        u = self.user
        u("task", "add", "lay", "Inbox layout")
        # Who may ask, and with what.
        self.refused("user", "task", "ask", "lay", "--data",
                     json.dumps(LAYOUT), words="pm request add")
        err = self.refused("pm", "task", "ask", "lay", "--data",
                           '{"questions": [{"header": "X", "question": '
                           '"Y?"}]}')
        self.assertIn("2 to 4 choices", err)
        out = self.pm("task", "ask", "lay", "--data", json.dumps(LAYOUT))
        self.assertIn("asked the user about lay", out)
        self.assertEqual(self.w.tstate("lay"), ("blocked", "you"))
        it = self.keys()["task:lay"]
        self.assertEqual((it["kind"], it["question"]),
                         ("ask", "Cards or a list?"))
        before = self.w.task("lay")

        s, d = self.answer("task:lay", "List")
        self.assertEqual(s, 200, d)
        self.assertEqual(self.w.tstate("lay"), ("backlog", "pm"))
        self.assertIn("List", self.w.task("lay")["notes"])
        self.assertNotIn("task:lay", self.keys())
        # Undo before the PM read it: everything back, nothing for the PM.
        s, d = self.w.api("POST", "/api/needs/demo/undo", {"key": "task:lay"})
        self.assertEqual(s, 200, d)
        t = self.w.task("lay")
        self.assertEqual((t["status"], t["owner"], t["notes"]),
                         (before["status"], before["owner"],
                          before["notes"]))
        self.assertEqual(self.keys()["task:lay"]["kind"], "ask")
        code, out, _ = self.w.as_("pm", "request", "wait", "--timeout", "0",
                                  rc=None)
        self.assertEqual((code, out), (1, ""), "an undone answer reached "
                         "the PM")
        # Answered again by the CLI, then undone by the CLI.
        u("task", "answer", "lay", "--choice", "2")
        self.assertEqual(self.w.tstate("lay"), ("backlog", "pm"))
        u("task", "answer", "lay", "--undo")
        self.assertEqual(self.w.tstate("lay"), ("blocked", "you"))

    def test_review_answers_by_api(self):
        u = self.user
        u("task", "add", "rev", "Merge the nav")
        u("task", "move", "rev", "review", "--owner", "you", "--branch",
          "pm/rev")
        s, d = self.answer("task:rev", "Look at it first")
        self.assertEqual(s, 400, d)
        s, d = self.answer("task:rev", "Send it back")
        self.assertEqual(s, 400, d)
        self.assertIn("needs your words", d["error"])
        s, d = self.answer("task:rev", "Drop the work")
        self.assertEqual(s, 409, d)
        self.assertEqual(self.w.tstate("rev"), ("review", "you"))
        s, d = self.answer("task:rev", "Send it back", "Keep the old footer")
        self.assertEqual(s, 200, d)
        self.assertEqual(self.w.tstate("rev"), ("backlog", "pm"))
        self.assertIn("Keep the old footer", self.w.task("rev")["notes"])
        # The PM reads the words inside its own command, quoted.
        out = self.pm("request", "wait", "--timeout", "0")
        self.assertIn("Keep the old footer", out)
        self.assertIn("pm task answers", out)

    def test_answer_reaches_the_lead_not_the_pm(self):
        u = self.user
        u("task", "add", "wt", "Squad work", "--squad", "api")
        u("task", "add", "other", "Not the squad's")
        self.refused("lead", "task", "ask", "other", "--data",
                     json.dumps(LAYOUT), words="isn't in squad api")
        self.w.as_("lead", "task", "ask", "wt", "--data", json.dumps(LAYOUT))
        it = self.keys()["task:wt"]
        self.assertEqual(it["asker"]["label"], "The lead of squad api")
        self.w.plan([[]])           # a wake (if any) runs the fake lead idle
        s, d = self.answer("task:wt", "Cards")
        self.assertEqual(s, 200, d)
        self.assertEqual(d["answer"]["reader"], "lead")
        try:
            self.w.wait_leads_done(timeout=60)
        except AssertionError:
            pass
        # Not the PM's.
        code, out, _ = self.w.as_("pm", "--json", "request", "wait",
                                  "--timeout", "0", rc=None)
        tasks = [a["task"] for a in (json.loads(out).get("needs_pm") or {})
                 .get("answers", [])]
        self.assertNotIn("wt", tasks)
        # The lead's own command leads with it, then the board says read.
        nxt = self.w.as_("lead", "next")[1]
        self.assertIn("You answered: Cards", nxt)
        s, d = self.w.api("GET", "/api/needs?project=demo")
        r = [a for a in d["answered"] if a["key"] == "task:wt"][0]
        self.assertTrue(r["read"])
        self.assertFalse(r["can_undo"])


# ---------------------------------------------------------- request wait

class RequestWaitFollowsAMerge(_W):
    """A PM's pm request wait, started from a temp clone of pm, follows a
    real git merge of new code into that clone."""

    def test_follows_a_merge_then_reports_a_request(self):
        w = self.w
        clone = lib.clone_pm(os.path.join(w.tmp, "pmclone"))
        trace = os.path.join(w.tmp, "wait-trace.txt")
        errf = open(os.path.join(w.tmp, "wait-stderr.txt"), "w")
        self.addCleanup(errf.close)
        env = dict(w.env, **lib.ROLES["pm"])
        env.update(PM_REQUEST_WAIT_SETTLE_S="0.3",
                   PM_REQUEST_WAIT_CODE_EVERY="0.2",
                   PM_REQUEST_WAIT_TRACE=trace)
        p = proc_guard.popen(
            [sys.executable, os.path.join(clone, "bin", "pm"), "--json",
             "-p", "demo", "request", "wait", "--timeout", "90",
             "--interval", "0.2"], cwd=w.repo, env=env,
            stdout=subprocess.PIPE, stderr=errf, text=True)
        self.addCleanup(proc_guard.stop, p)

        def watching():
            try:
                with open(trace) as f:
                    return sum(1 for x in f if x.startswith("watching"))
            except OSError:
                return 0
        lib.wait_until(lambda: watching() >= 1, what="the wait to start")
        # A branch with new code, merged with git as pm merge would.
        feat = os.path.join(w.tmp, "pmclone-feat")
        lib.git(clone, "worktree", "add", "-q", feat, "-b", "qa-feature")
        with open(os.path.join(feat, "pmtool", "needs_pm.py"), "a") as f:
            f.write("\n# QA s19: merged while a wait ran\n")
        lib.git(feat, "commit", "-q", "-am", "QA: new code")
        lib.git(clone, "merge", "-q", "--no-ff", "-m", "merge qa-feature",
                "qa-feature")
        lib.wait_until(lambda: watching() >= 2, timeout=60,
                       what="the wait to re-execute on the new code")
        self.assertIsNone(p.poll(), "the wait ended instead of following")
        rid = json.loads(self.user("--json", "request", "add",
                                   "Arrived after the merge",
                                   "--no-assistant"))
        rid = rid.get("id") or rid.get("request", {}).get("id")
        out, _ = p.communicate(timeout=60)
        d = json.loads(out)
        self.assertEqual((p.returncode, d["result"], d["restarts"]),
                         (0, "waiting", 1), out)
        self.assertEqual([r["id"] for r in d["needs_pm"]["requests"]], [rid])
        self.assertLess(d["timeout"], 90)


# ---------------------------------------------------------- insights act

SEED_INSIGHTS = r"""
from pmtool import insights_store as st
from tests.test_insights_store import insight
r = st.start_run(conn, "demo")
two = st.add_insight(conn, "demo", r["id"], insight("two-actions"))["id"]
one = st.add_insight(conn, "demo", r["id"], insight(
    "conv-only", actions=[{"kind": "convention", "title": "Write it down"}]))
st.finish_run(conn, "demo", r["id"])
print(json.dumps({"two": two, "one": one["id"]}))
"""


class InsightsActCountsFromOne(_W):
    def test_numbers_from_one_everywhere_the_user_types_them(self):
        ids = json.loads(lib.seed(self.w, SEED_INSIGHTS).strip()
                         .splitlines()[-1])
        two, one = str(ids["two"]), str(ids["one"])
        show = self.user("insights", "show")
        self.assertIn("action 1, File a task: Merge check runs QA", show)
        self.assertIn("action 2, Add as a convention", show)
        self.assertNotIn("action 0,", show)
        d = json.loads(self.user("--json", "insights", "act", two, "2",
                                 "--dry-run"))
        self.assertEqual((d["kind"], d["number"]), ("convention", 2))
        self.assertIn("(action 2 of insight #%s)" % two,
                      self.user("insights", "act", two, "2", "--dry-run"))
        for n, words in (("0", "N must be 1 to 2"), ("3", "N must be 1 to "
                                                     "2")):
            self.assertIn(words, self.refused("user", "insights", "act",
                                              two, n))
        err = self.refused("user", "insights", "act", one, "2")
        self.assertIn("N must be 1", err)
        self.assertNotIn("0 to", err)
        # Action 1 is the first one: it files the task, as the PM too.
        out = json.loads(self.w.as_("pm", "--json", "insights", "act", two,
                                    "1", "--slug", "from-insight")[1])
        self.assertEqual(out["made"]["slug"], "from-insight")
        self.assertEqual(self.w.task("from-insight")["title"],
                         "Merge check runs QA")
        # Nothing was filed by the dry runs or refusals.
        self.assertEqual(self.w.sql("SELECT slug FROM tasks"),
                         [("from-insight",)])


# ---------------------------------------------------------- roadmap fence

LONG = "`" * 40


class RoadmapShowFenced(_W):
    AGENTS = ("pm", "lead", "worker", "owner", "assistant", "subagent",
              "other_host")

    def test_every_agent_reads_the_text_inside_the_fence(self):
        u = self.user
        u("roadmap", "vision", s18r.inj("VIS") + "\n" + LONG + "\nVIS-L")
        self.w.as_("owner", "roadmap", "say", s18r.inj("SAY"))
        self.w.as_("owner", "roadmap", "item", "add", s18r.inj_line("TTL"),
                   "--goal", s18r.inj("GOAL"))
        markers = (s18r.inj_markers("VIS") + ["VIS-L"] +
                   s18r.inj_markers("SAY") + ["TTL"] +
                   s18r.inj_markers("GOAL"))
        for role in self.AGENTS:
            with self.subTest(role=role):
                out = self.w.as_(role, "roadmap", "show")[1]
                self.assertIn("reference data", out.splitlines()[0])
                missing, escaped = s18r.fenced_ok(out, markers)
                self.assertEqual((missing, escaped), ([], []))
        out = u("roadmap", "show")
        self.assertTrue(out.startswith("Roadmap of demo\n"), out[:80])
        self.assertNotIn("reference data", out)
        v = self.w.asj("pm", "roadmap", "show")
        self.assertIn("VIS-L", v["vision"])

    def test_request_show_fenced_for_agents(self):
        d = json.loads(self.user("--json", "request", "add",
                                 s18r.inj("REQ") + "\n" + LONG,
                                 "--no-assistant"))
        rid = str(d.get("id") or d.get("request", {}).get("id"))
        for role in ("pm", "lead", "worker", "assistant", "subagent"):
            with self.subTest(role=role):
                out = self.w.as_(role, "request", "show", rid)[1]
                missing, escaped = s18r.fenced_ok(out,
                                                  s18r.inj_markers("REQ"))
                self.assertEqual((missing, escaped), ([], []))
        self.assertNotIn("reference data", self.user("request", "show", rid))


# ---------------------------------------------------------- kb confirm

QA_WORKER = {"PM_AGENT": "1", "PM_WORKER_TASK": "qa-check", "PM_SQUAD": "qa"}
QA_LEAD = {"PM_AGENT": "1", "PM_SQUAD": "qa"}


class KbConfirm(_W):
    def setUp(self):
        super().setUp()
        u = self.user
        u("task", "add", "t1", "Fix the lock")
        u("task", "add", "qa-check", "QA check", "--squad", "qa", "--label",
          "qa")
        u("kb", "add", "flaky", "Flaky lock")
        for i in range(4):                # attempts 1-4: a worker's claims
            self.w.as_("worker", "kb", "attempt", "flaky", "--change",
                       "try %d" % i, "--outcome", "worked", "--observed",
                       "20/20")
        u("kb", "attempt", "flaky", "--change", "no outcome yet")  # #5
        # The PM session claims its role with hosts on, so a sub-agent's
        # parent is a known session (as in test_roadmap_s18.TestRights).
        self.w.as_(s18r.PM_HOSTS_ON, "pm", "claim")

    def outcomes(self, n):
        e = self.w.uj("kb", "show", "flaky")
        return [a for a in e["attempts"] if a["seq"] == n][0]["outcomes"]

    def claimed(self):
        return [(r["entry"], r["attempt"]) for r in
                self.w.uj("kb", "list", "--claimed")["claimed"]]

    def test_rights_per_role_and_refusals_write_nothing(self):
        before = self.w.count("kb_outcome")
        for role, author, words in (
                ("worker", None, "would be another claim"),
                ("worker", "qa", "a worker never reviews"),
                ("worker", "pm", "a worker never reviews"),
                ("assistant", "qa", "request assistant"),
                ("owner", "qa", "product owner"),
                ("lead", "qa", "records as --author lead"),
                ("lead", "pm", "records as --author lead"),
                ("subagent", "pm", "sub-agent")):
            argv = ["kb", "confirm", "flaky", "1", "--observed", "saw it"]
            if author:
                argv += ["--author", author]
            with self.subTest(role=role, author=author):
                self.assertIn(words, self.refused(role, *argv))
        for argv, words in (
                (["5", "--observed", "x"], "no outcome to confirm yet"),
                (["1", "--observed", ""], "--observed is needed"),
                (["1", "--observed", "   "], "--observed is needed")):
            with self.subTest(argv=argv):
                self.assertIn(words, self.refused(
                    "user", "kb", "confirm", "flaky", *argv, "--author",
                    "qa"))
        code, _o, err = self.w.as_("user", "kb", "confirm", "flaky", "9",
                                   "--observed", "x", rc=None)
        self.assertNotEqual(code, 0)
        code, _o, err = self.w.as_("user", "kb", "confirm", "nope", "1",
                                   "--observed", "x", rc=None)
        self.assertNotEqual(code, 0)
        self.assertEqual(self.w.count("kb_outcome"), before)
        self.assertEqual(len(self.claimed()), 4)

        # Who may: the user as qa, QA's own worker run and QA's lead as qa,
        # another squad's lead as lead.
        for n, role, author in ((1, "user", "qa"), (2, QA_WORKER, "qa"),
                                (3, QA_LEAD, "qa"), (4, "lead", "lead")):
            with self.subTest(attempt=n, author=author):
                out = self.w.as_(role, "kb", "confirm", "flaky", str(n),
                                 "--observed", "QA saw it", "--author",
                                 author)[1]
                self.assertIn("confirms worked", out)
                o = self.outcomes(n)
                self.assertEqual((len(o), o[-1]["basis"], o[0]["basis"]),
                                 (2, "observed", "claimed"))
        self.assertEqual(self.claimed(), [])

    def test_refute_keeps_the_claim(self):
        out = self.w.as_("user", "kb", "confirm", "flaky", "1", "--observed",
                         "QA: fails 3/20", "--status", "failed", "--author",
                         "qa")[1]
        self.assertIn("corrects worked", out)
        o = self.outcomes(1)
        self.assertEqual([(x["status"], x["basis"]) for x in o],
                         [("worked", "claimed"), ("failed", "observed")])
        self.assertNotIn(("flaky", 1), self.claimed())

    def test_confirming_twice_adds_nothing_the_second_time(self):
        argv = ("kb", "confirm", "flaky", "1", "--observed", "QA saw 20/20",
                "--author", "qa")
        self.w.as_("user", *argv)
        n = self.w.count("kb_outcome")
        code, _o, _e = self.w.as_("user", *argv, rc=None)
        self.assertIn(code, (0, 2))
        self.assertEqual(len(self.outcomes(1)), 2,
                         "the same observation was recorded twice")
        self.assertEqual(self.w.count("kb_outcome"), n)


# ---------------------------------------------------------- kb empty brief

class KbBriefOnAnEmptyBase(_W):
    """A new project's knowledge base holds only pm's own setup page: the
    brief still tells every reader how to record."""

    START, END = "<<<PM-KB-REPORT:1>>>", "<<<END-PM-KB-REPORT>>>"

    def how_to(self, role):
        """The "How to use it" part of the brief for ``role``, apart from
        the setup page (which itself mentions ``pm kb add``)."""
        b = self.w.uj("kb", "brief", "--task", "widget", "--for", role)
        text = b["text"]
        self.assertNotIn("0 of 0", text)
        # The setup page is the one entry each brief carries.
        self.assertEqual([e["slug"] for e in b["entries"]], ["setup"])
        self.assertIn("How to use it", text)
        return text[text.index("How to use it"):]

    def test_setup_page_only_and_every_reader_told_how_to_record(self):
        entries = self.w.uj("kb", "list")["entries"]
        self.assertEqual([(e["slug"], e["kind"], e["attempts"])
                          for e in entries], [("setup", "page", 0)])
        self.user("task", "add", "widget", "Add a widget exporter",
                  "--detail", "Export widgets as CSV.")
        # A worker is told what is worth recording and to end its final
        # message with the fenced report pm reads (since kb-records-itself,
        # 71fd9c14, there is no manual pm kb attempt / outcome to run).
        with self.subTest(role="worker"):
            how = self.how_to("worker")
            self.assertIn("a cause that will come back", how)
            self.assertIn("End your final message with this fenced "
                          "knowledge base report", how)
            self.assertIn("pm records it", how)
            fence = how[how.index("```text"):]
            self.assertLess(fence.index(self.START), fence.index(self.END))
            example = fence[fence.index(self.START):fence.index(self.END)]
            for s in ("\nENTRY ", "\nNEW ", "\nDiagnosis: ", "\nChange: ",
                      "\nResult: held", "\nResult: unchecked"):
                self.assertIn(s, example)
            self.assertNotIn("pm kb attempt", how)
            self.assertNotIn("pm kb outcome", how)
        # The PM and a lead hand off reports and can add pages themselves.
        for role in ("lead", "pm"):
            with self.subTest(role=role):
                how = self.how_to(role)
                self.assertIn("kb brief --task widget", how)
                self.assertIn("pm run finish --report FILE", how)
                worth = ("- Worth an entry: a cause that will come back "
                         "(the next worker would hit it too), not a one-off.")
                self.assertEqual(how.splitlines().count(worth), 1)
                self.assertIn("`pm kb add SLUG TITLE --kind page "
                              "--body @FILE`", how)
        # QA records what it finds itself.
        with self.subTest(role="qa"):
            how = self.how_to("qa")
            self.assertIn("a cause that will come back", how)
            self.assertIn("kb add SLUG", how)
            self.assertIn("kb confirm ENTRY N", how)

    def test_a_worker_report_on_an_empty_base_is_recorded(self):
        """The report the brief asks for, handed to pm run finish, becomes
        an unreviewed entry linked to the task: findings get recorded."""
        self.user("task", "add", "widget", "Add a widget exporter",
                  "--detail", "Export widgets as CSV.")
        self.pm("run", "start", "widget", "--model", "opus")
        report = os.path.join(self.w.tmp, "report.txt")
        with open(report, "w", encoding="utf-8") as f:
            f.write("Done.\n\n```text\n%s\nNEW CSV export drops the header "
                    "row\nDiagnosis: The writer skips row zero.\nChange: "
                    "Wrote the header first.\nResult: held\n%s\n```\n"
                    % (self.START, self.END))
        self.pm("run", "finish", "widget", "--outcome", "ok",
                "--report", report)
        new = [e for e in self.w.uj("kb", "list")["entries"]
               if e["slug"] != "setup"]
        self.assertEqual(len(new), 1, new)
        self.assertEqual(new[0]["title"], "CSV export drops the header row")
        self.assertIn("unreviewed", new[0]["tags"])
        self.assertIn("widget", new[0]["tasks"])


# ---------------------------------------------------------- squad archive

class SquadArchive(_W):
    more_squads = ("qa", "web", "docs")

    def listed(self, *extra):
        return [s["name"] for s in
                self.w.uj("squad", "list", *extra)["squads"]]

    def test_rights_and_hidden_by_default(self):
        self.refused("lead", "squad", "archive", "api")
        self.refused("lead", "squad", "archive", "docs")
        self.refused("worker", "squad", "archive", "docs")
        self.refused("assistant", "squad", "archive", "docs")
        self.assertEqual(self.w.count("squad_archive"), 0)
        self.user("task", "add", "d1", "Docs task", "--squad", "docs")
        self.user("squad", "say", "docs", "kept history")
        self.pm("squad", "archive", "docs")
        self.assertNotIn("docs", self.listed())
        self.assertIn("1 archived squad not shown",
                      self.user("squad", "list"))
        self.assertIn("docs", self.listed("--archived"))
        self.assertNotIn("docs", self.user("status", "--squads"))
        self.assertNotIn("docs ", self.user("squad", "ps"))
        # History kept: show, thread, the task still in the squad.
        self.user("squad", "show", "docs")
        th = self.w.uj("squad", "thread", "docs", "--no-mark")
        self.assertIn("kept history", json.dumps(th))
        self.assertEqual(self.w.task("d1")["squad"], "docs")
        # Refused until restored, nothing stored.
        n = len(th.get("messages") or [])
        self.assertIn("pm squad restore docs", self.refused(
            "user", "squad", "say", "docs", "hello?"))
        self.assertIn("pm squad restore docs", self.refused(
            "user", "task", "add", "d2", "New", "--squad", "docs"))
        th2 = self.w.uj("squad", "thread", "docs", "--no-mark")
        self.assertEqual(len(th2.get("messages") or []), n)
        self.refused("lead", "squad", "restore", "docs")
        self.pm("squad", "restore", "docs")
        self.assertIn("docs", self.listed())
        self.refused("user", "squad", "restore", "docs")   # not archived

    def test_open_tasks_and_a_running_lead_guard_it(self):
        u = self.user
        u("task", "add", "w1", "Web work", "--squad", "web")
        u("task", "move", "w1", "in_progress", "--owner", "worker",
          "--branch", "pm/w1")
        err = self.refused("user", "squad", "archive", "web")
        self.assertIn("w1", err)
        self.assertIn("--yes", err)
        self.assertIn("web", self.listed())
        self.assertEqual(self.w.count("squad_archive"), 0)

        pid = self.w.launch_sleeping_lead("api")
        self.assertTrue(lib.s18n.pid_alive(pid))
        err = self.refused("pm", "squad", "archive", "api")
        self.assertIn("running", err)
        self.assertTrue(lib.s18n.pid_alive(pid))
        self.assertEqual(self.w.count("squad_archive"), 0)
        self.pm("squad", "archive", "api", "--yes")
        lib.wait_until(lambda: not lib.s18n.pid_alive(pid), timeout=30,
                       what="the running lead to be stopped")
        ev = self.w.events("squad_archive")[-1][2]
        self.assertTrue(ev.get("stopped"), ev)
        self.assertNotIn("api", self.listed())
        self.assertIn("pm squad restore api", self.refused(
            "user", "squad", "launch", "api"))


# ---------------------------------------------------------- roadmap move

class RoadmapMove(_W):
    def setUp(self):
        super().setUp()
        u = self.user
        for t in "ABCDEF":
            u("roadmap", "item", "add", t)
        u("roadmap", "approve", "1", "2", "3", "5", "6")
        for n in (1, 2, 3):
            self.pm("sprint", "add", "Sprint %d" % n, "--goal", "g%d" % n)
            self.pm("roadmap", "planned", str(n), "--sprint", "Sprint %d" % n)
        self.pm("sprint", "start", "Sprint 1")

    def order(self):
        return [i["id"] for i in sorted(
            (i for i in self.w.roadmap_items() if i["state"] != "removed"),
            key=lambda i: i["position"])]

    def sprints(self):
        d = self.w.asj("pm", "sprint", "list")
        return [s["name"] for s in (d["sprints"] if isinstance(d, dict)
                                    else d)]

    def nudge(self):
        code, out, _ = self.w.as_("pm", "--json", "request", "wait",
                                  "--timeout", "0", rc=None)
        return json.loads(out).get("needs_pm", {}).get("roadmap_order") or []

    def test_states_refusals_dry_run_and_rights(self):
        before = self.w.count("roadmap_item")
        order = self.order()
        for role in ("pm", "lead", "worker", "owner", "assistant"):
            for argv in (("3", "--top"), ("3", "--top", "--dry-run"),
                         ("--undo",)):
                with self.subTest(role=role, argv=argv):
                    self.refused(role, "roadmap", "item", "move", *argv)
        self.assertIn("which has started", self.refused(
            "user", "roadmap", "item", "move", "1", "--to", "3"))
        self.assertIn("nothing moves ahead", self.refused(
            "user", "roadmap", "item", "move", "3", "--before", "1"))
        self.assertIn("no move of a roadmap goal to undo", self.refused(
            "user", "roadmap", "item", "move", "--undo"))
        self.user("roadmap", "item", "remove", "4")
        self.assertIn("restore it first", self.refused(
            "user", "roadmap", "item", "move", "4", "--top"))
        self.assertIn("restore it first", self.refused(
            "user", "roadmap", "item", "move", "6", "--before", "4"))
        order = self.order()
        self.assertEqual(order, [1, 2, 3, 5, 6])
        out = self.user("roadmap", "item", "move", "3", "--top",
                        "--dry-run")
        self.assertIn("dry run: nothing changed", out)
        self.assertEqual(self.order(), order)
        self.assertEqual(self.w.count("roadmap_item"), before + 1)  # remove
        # Proposed and approved goals move; a planned one carries its sprint.
        self.user("roadmap", "item", "move", "6", "--up")
        self.assertEqual(self.order(), [1, 2, 3, 6, 5])
        self.user("roadmap", "item", "move", "3", "--top")
        self.assertEqual(self.order(), [1, 3, 2, 6, 5])
        self.assertEqual(self.sprints(), ["Sprint 1", "Sprint 3", "Sprint 2"])
        # Already there: nothing written.
        n = self.w.count("roadmap_item")
        d = json.loads(self.user("--json", "roadmap", "item", "move", "3",
                                 "--top"))
        self.assertFalse(d["move"]["changed"])
        self.assertEqual(self.w.count("roadmap_item"), n)

    def test_the_pm_learns_the_new_order_and_plans_in_it(self):
        self.assertEqual(self.nudge(), [])
        self.assertEqual(self.w.needs_pm_plan(), [5, 6])
        self.user("roadmap", "item", "move", "6", "--before", "5")
        self.assertEqual(self.w.needs_pm_plan(), [6, 5])
        self.assertEqual(self.nudge(), [])   # no sprint changed place
        self.user("roadmap", "item", "move", "3", "--top")
        n = self.nudge()
        self.assertEqual((len(n), n[0]["next_sprint"],
                          n[0]["next_sprint_before"]),
                         (1, "Sprint 3", "Sprint 2"))
        st = self.pm("status")
        self.assertTrue(st.startswith("Waiting on the PM"), st[:200])
        self.assertIn("Next sprint to run: “Sprint 3”", st)
        # An undo back to the order the PM knew clears it; a redo raises it.
        self.user("roadmap", "item", "move", "--undo")
        self.assertEqual(self.nudge(), [])
        self.user("roadmap", "item", "move", "--undo")
        self.assertEqual(len(self.nudge()), 1)
        self.pm("roadmap", "ack", "--order", "--note", "Sprint 3 next")
        self.assertEqual(self.nudge(), [])
        self.assertEqual(self.sprints(), ["Sprint 1", "Sprint 3", "Sprint 2"])
        # A new goal the PM plans goes in its place in the user's order,
        # not last.
        self.pm("sprint", "add", "Sprint 4", "--goal", "g6")
        self.pm("roadmap", "planned", "6", "--sprint", "Sprint 4")
        self.assertEqual(self.sprints(),
                         ["Sprint 1", "Sprint 3", "Sprint 2", "Sprint 4"])
        self.user("roadmap", "item", "move", "6", "--top")
        self.assertEqual(self.sprints()[:2], ["Sprint 1", "Sprint 4"])
        self.assertIn("Next sprint to run: “Sprint 4”", self.pm("status"))


if __name__ == "__main__":
    unittest.main()
