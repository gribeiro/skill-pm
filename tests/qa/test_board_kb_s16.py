"""QA of Sprint 16's Knowledge page (qa-s15-kb, kb-board-page and the
board side of kb-spike-results) in one headless Chrome.

``scripts/qa/s16_kb_lib.KBBoard``: scripts/qa/board_qa.Board (the board
seed in a temp PM_DB/PM_HOME, an in-process server on a free port, never
8765) plus knowledge base entries written with pmtool.kb, some carrying
HTML/script payloads in every field. One Chrome for the whole module, killed
on exit (process group, finally and atexit). Screenshots go to
<tmp>/pm-qa-s16-kb/shots unless QA_SHOTS_DIR is set; the committed set is
in docs/qa/shots/sprint-15/kb/ (QA_SHOTS_DIR=docs/qa/shots/sprint-15/kb to
re-write it).

Skipped when Chrome isn't found. Open bugs are ``expectedFailure`` and
name their task. Report: docs/qa/sprint-15/kb.md.

Run: python3 -m unittest tests.qa.test_board_kb_s16
"""

import json
import os
import subprocess
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "scripts", "qa"))

import s16_kb_lib as L  # noqa: E402

PROJECT = "shop"
WIDTHS = (390, 1024, 1440)
THEMES = ("light", "dark")

HTML = "\n".join([
    "<script>window.__pwned=1</script>",
    '<img src=x onerror="window.__pwned=2">',
    '"><svg onload=window.__pwned=3>',
    "[click me](javascript:window.__pwned=4)",
    "javascript:window.__pwned=5",
    "data:text/html,<script>window.__pwned=6</script>",
    "![an image](http://127.0.0.1:9/qa-kb.png)",
    '<a href="javascript:window.__pwned=7">raw link</a>',
    '<iframe src="javascript:window.__pwned=8"></iframe>',
    "`<b>code</b>` and **<i onmouseover=window.__pwned=9>bold</i>**",
    'http://ok.example/"onmouseover="window.__pwned=12" x="',
    "https://ok.example/a?b=<b>c</b>",
    "",
    "| head <img src=x onerror=window.__pwned=10> | two |",
    "|---|:--:|",
    "| [x](javascript:window.__pwned=11) | <script>window.__pwned=13</script> |",
    "| `code|cell` | http://ok.example/\"><b>x</b> |",
    "",
    "```html",
    "<script>window.__pwned=14</script>",
    "```",
    "- list <svg/onload=window.__pwned=15>",
    "# heading <img src=x onerror=window.__pwned=16>",
])
TITLE = '<img src=x onerror="window.__pwned=20"> Script "title" & </h3><b>x'


def seed(conn):
    """board_qa's seed, then tasks and knowledge base entries in shop."""
    import board_qa
    from pmtool import db, kb
    facts = board_qa.seed(conn)
    for slug, title, extra in (
            ("kb-task-1", "Make pm merge survive a stale lock", {}),
            ("kb-task-2", "Second task", {}),
            ("spike-store", "Spike: which store", {"labels": ["spike"]})):
        db.add_task(conn, PROJECT, slug, title, detail="Done when it works.",
                    sprint="Sprint 3", **extra)
    db.update_task(conn, PROJECT, "spike-store", status="done")

    def prov(author="worker", host="claude-code", task="kb-task-1", run=None,
             writer="agent"):
        return {"writer": writer, "author": author, "host": host,
                "task": task, "run": run}
    kb.add_entry(conn, PROJECT, "stale-lock", "pm merge fails on a stale "
                 "index.lock", summary="The lock is left by a crashed merge."
                 "\n\nEvidence: QA reports of Sprints 11-14.",
                 tags=["git", "merge"], tasks=["kb-task-1"], writer="agent",
                 prov=prov())
    kb.add_attempt(conn, PROJECT, "stale-lock", "Retry the merge 3 times",
                   rationale="The lock looked transient",
                   predicted="test_merge_lock passes 20 of 20",
                   files=["pmtool/merge.py"], writer="agent", prov=prov())
    kb.record_outcome(conn, PROJECT, "stale-lock", 1, "failed",
                      observed="test_merge_lock: 0 of 20", writer="agent",
                      prov=prov())
    kb.record_outcome(conn, PROJECT, "stale-lock", 1, "failed",
                      observed="pm review: confirmed", correct=True,
                      writer="agent", prov=prov(author="pm"))
    kb.add_attempt(conn, PROJECT, "stale-lock", "Remove the lock when its pid "
                   "is gone", predicted="20 of 20", writer="agent",
                   prov=prov(task="kb-task-2"))
    # Every field with HTML/script payloads, by an agent.
    kb.add_entry(conn, PROJECT, "html-inj", TITLE, summary=HTML, body=HTML,
                 tags=["security"], tasks=["kb-task-1"], writer="agent",
                 prov=prov())
    kb.add_attempt(conn, PROJECT, "html-inj", HTML, rationale=HTML,
                   predicted=HTML, files=["<img src=x onerror=window.__pwned"
                                          "=30>.md", "a\"onclick=\"x.md"],
                   outcome="mixed", observed=HTML, writer="agent", prov=prov())
    # Who checked it: the PM records an attempt and its outcome at once
    # (the brief's pm/lead instructions), and a worker's outcome from
    # another task.
    kb.add_entry(conn, PROJECT, "labels", "Outcome labels", writer="agent",
                 prov=prov())
    kb.add_attempt(conn, PROJECT, "labels", "Sent back at review",
                   outcome="failed", observed="review: the test still fails",
                   writer="agent", prov=prov(author="pm"))
    kb.add_attempt(conn, PROJECT, "labels", "A worker's fix", writer="agent",
                   prov=prov())
    kb.record_outcome(conn, PROJECT, "labels", 2, "worked",
                      observed="my own test passes", writer="agent",
                      prov=prov(task="kb-task-2"))
    kb.add_entry(conn, PROJECT, "conventions", "How changes are made here",
                 kind="page", body="Work in a worktree.\n\n- one\n- two",
                 tags=["convention"], writer="user",
                 prov={"writer": "user", "author": "you", "host": "terminal"})
    kb.add_entry(conn, PROJECT, "spike-store", "Spike: which store",
                 kind="page", summary="Decision: SQLite now; Postgres later.",
                 body="# Which store\n\nDecision: SQLite now.\n\n## Why\n\nOne "
                      "writer.\n\n---\nSource: `docs/spikes/store.md`, from "
                      "spike task spike-store.", tags=["spike"],
                 tasks=["spike-store"], writer="agent",
                 prov=prov(author="pm", task="spike-store"))
    return facts


def chrome():
    import board_qa
    return board_qa.chrome_path()


@unittest.skipIf(chrome() is None, "headless Chrome not found")
class TestKnowledgePage(unittest.TestCase):
    """kb-board-page: browse, search, read, edit, remove with undo, the
    task sheet's section, injection, keyboard, widths and themes."""

    @classmethod
    def setUpClass(cls):
        cls.kbb = L.KBBoard(seed, shots=L.SHOTS)
        cls.b = cls.kbb.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.kbb.__exit__(None, None, None)

    # ---- helpers
    def page(self, entry=None, width=1440, theme="light"):
        b = self.b
        b.open("/kb", width=width, theme=theme, project=PROJECT)
        b.wait("document.querySelector('.kb .kb-list, .kb .kb-empty')")
        if entry:
            b.js("location.hash = 'entry=' + %s; true" % json.dumps(entry))
            b.wait("document.querySelector('.kb-entry .kb-entry-head')")
            b.settle(0.4)

    def no_injection(self):
        b = self.b
        got = b.js("""(function(){
          var root = document.querySelector('.kb') || document.body;
          var bad = [];
          if (window.__pwned !== undefined) bad.push('pwned=' + window.__pwned);
          root.querySelectorAll('script,img,svg,iframe,object,embed,b,i,h1').forEach(function(n){
            if (!n.closest('.kb-actions,.badge')) bad.push(n.tagName);
          });
          root.querySelectorAll('*').forEach(function(n){
            for (var i = 0; i < n.attributes.length; i++) {
              var a = n.attributes[i].name;
              if (/^on/i.test(a)) bad.push(n.tagName + '@' + a);
            }
          });
          root.querySelectorAll('a[href]').forEach(function(a){
            var u = new URL(a.href, location.href);
            if (!/^https?:$/.test(u.protocol)) bad.push('href ' + a.getAttribute('href'));
            if (/[<>"]/.test(a.getAttribute('href'))) bad.push('href chars ' + a.getAttribute('href'));
          });
          return bad;})()""")
        self.assertEqual(got, [])

    def open_sheet(self, slug):
        b = self.b
        b.open("/", width=1440, theme="light", project=PROJECT)
        b.click(b.card_sel(slug))
        b.wait("document.getElementById('detail').open")
        b.settle(0.4)

    def origin_labels(self):
        return self.b.js("Array.from(document.querySelectorAll('.kb-outcome'))"
                         ".map(function(o){var t=o.querySelector('.kb-origin');"
                         "return t?t.textContent:null;})")

    def history(self, slug):
        return self.b.sql("SELECT h.* FROM kb_history h JOIN kb_entries e ON "
                          "e.id = h.entry_id WHERE e.slug = ? ORDER BY h.id",
                          (slug,))

    # ---- tests
    def test_1_widths_and_themes(self):
        b = self.b
        for width in WIDTHS:
            for theme in THEMES:
                with self.subTest(width=width, theme=theme, view="list"):
                    self.page(width=width, theme=theme)
                    b.shot("kb-list-%d-%s" % (width, theme))
                    self.assertEqual(b.layout(contrast_root=".kb"), [])
                with self.subTest(width=width, theme=theme, view="entry"):
                    self.page("stale-lock", width=width, theme=theme)
                    b.shot("kb-entry-%d-%s" % (width, theme))
                    probs = b.layout(contrast_root=".kb")
                    self.assertEqual(probs, [])
                    # Predicted next to observed from 1024 px, stacked below.
                    side = b.js("(function(){var p=document.querySelector('.kb-pvo');"
                                "var k=p.children;return k[0].getBoundingClientRect().top"
                                "===k[1].getBoundingClientRect().top})()")
                    self.assertEqual(side, width >= 1024)

    def test_2_injection_renders_as_text(self):
        b = self.b
        self.page()
        self.no_injection()
        b.shot("kb-injection-list-1440-light")
        self.page("html-inj")
        self.no_injection()
        text = b.js("document.querySelector('.kb-entry').textContent")
        self.assertIn("<script>window.__pwned=1</script>", text)
        self.assertIn('<img src=x onerror="window.__pwned=20">', b.text(
            "#kb-entry-title"))
        # A table and a code block came out of the text conventions.
        self.assertTrue(b.js("!!document.querySelector('.kb-entry .kb-table table th')"))
        self.assertTrue(b.js("!!document.querySelector('.kb-entry pre code')"))
        links = b.js("Array.from(document.querySelectorAll('.kb-entry a[href]'))"
                     ".map(function(a){return a.getAttribute('href')})")
        self.assertTrue(all(h.startswith(("http://", "https://", "/kb"))
                            for h in links), links)
        b.shot("kb-injection-entry-1440-light")
        # Search snippets, history and the task sheet render it as text too.
        b.js("document.querySelector('.kb-history').open = true; true")
        self.no_injection()
        self.page()
        b.click("#kb-q")
        b.type("pwned")
        b.wait("document.querySelectorAll('.kb-row').length >= 1 && "
               "/match/.test(document.querySelector('.kb-count').textContent)")
        self.no_injection()
        self.open_sheet("kb-task-1")
        b.wait("document.querySelector('.kb-sheet .kb-sheet-entry')", timeout=10)
        self.assertEqual(b.js("window.__pwned"), None)
        sheet = b.js("Array.from(document.querySelectorAll('.kb-sheet img,.kb-sheet script,"
                     ".kb-sheet svg')).length")
        self.assertEqual(sheet, 0)
        b.js("document.querySelector('.kb-sheet').scrollIntoView({block:'center'}); true")
        b.settle(0.3)
        b.shot("kb-task-sheet-section-1440-light")
        b.key("Escape")

    def test_3_keyboard_g_k_search_open_edit(self):
        b = self.b
        b.open("/", width=1440, theme="light", project=PROJECT)
        b.js("document.activeElement && document.activeElement.blur(); true")
        b.key("g")
        b.key("k")
        b.wait("location.pathname === '/kb' && document.querySelector('.kb .kb-list')")
        # Tab reaches the search box, then the rows; Enter opens an entry.
        b.js("document.getElementById('kb-q').focus(); true")
        b.type("stale lock")
        b.wait("document.querySelectorAll('.kb-row').length === 1")
        for _ in range(12):
            b.key("Tab")
            if (b.active() or {}).get("cls") == "kb-row-title":
                break
        self.assertEqual((b.active() or {}).get("cls"), "kb-row-title")
        b.key("Enter")
        b.wait("document.activeElement && document.activeElement.id === 'kb-entry-title'")
        b.shot("kb-keyboard-entry-focus-1440-light")
        for _ in range(6):
            b.key("Tab")
            if (b.active() or {}).get("text") == "Edit":
                break
        self.assertEqual((b.active() or {}).get("text"), "Edit")
        b.key("Enter")
        b.wait("document.getElementById('kb-dialog') && document.getElementById('kb-dialog').open")
        b.shot("kb-edit-dialog-1440-light")
        b.key("Escape")
        time.sleep(0.4)
        self.assertFalse(b.js("document.getElementById('kb-dialog').open"))
        self.assertEqual((b.active() or {}).get("text"), "Edit")
        # Every control in the page has a name; the AX tree has the headings.
        unnamed = b.js("Array.from(document.querySelectorAll('.kb button,.kb a,.kb input,.kb select'))"
                       ".filter(function(n){return __qa.shown(n) && !((n.getAttribute('aria-label')||"
                       "n.textContent||n.title||'').trim())}).map(function(n){return n.outerHTML.slice(0,80)})")
        self.assertEqual(unnamed, [])
        ax = b.cdp.call("Accessibility.getFullAXTree")["nodes"]
        heads = [n.get("name", {}).get("value") for n in ax
                 if n.get("role", {}).get("value") == "heading"]
        for h in ("pm merge fails on a stale index.lock", "Attempt 1"):
            self.assertIn(h, heads)
        self.assertTrue({"attempts", "diagnosis"} <= {(h or "").lower()
                                                      for h in heads}, heads)
        named = [n for n in ax if n.get("role", {}).get("value") == "button"
                 and not n.get("ignored") and not (n.get("name", {}).get("value") or "").strip()]
        self.assertEqual(named, [])

    # qa-bug-kb-headings-uppercase-names: fixed in fix-s15-kb
    def test_3b_section_names_not_upper_case(self):
        """The entry's section headings (Diagnosis, Attempts, Summary, ...)
        and field labels are upper-cased by CSS, and Chrome exposes the
        upper-case text as their accessible names ('DIAGNOSIS',
        'ATTEMPTS'), as with the 'NO MILESTONE' group fixed in Sprint 14."""
        self.page("stale-lock")
        ax = self.b.cdp.call("Accessibility.getFullAXTree")["nodes"]
        names = [n.get("name", {}).get("value") or "" for n in ax
                 if n.get("role", {}).get("value") in ("heading",
                                                       "StaticText")]
        shout = [x for x in names if x in ("DIAGNOSIS", "ATTEMPTS", "CHANGE",
                                           "PREDICTED", "OBSERVED", "WHY")]
        self.assertEqual(shout, [])

    def test_4_user_edit_is_the_users_and_agents_stay_agents(self):
        b = self.b
        self.page("conventions")
        b.click('[data-k="edit"]')
        b.wait("document.getElementById('kb-dialog').open")
        b.js("(function(){var i=document.querySelector('#kb-dialog input[type=text]');"
             "i.focus();i.select();})(); true")
        b.type("How changes are made here, edited on the board")
        b.key("Enter", "ctrl")
        b.wait("!document.getElementById('kb-dialog').open")
        b.wait("document.getElementById('kb-entry-title').textContent.indexOf('edited on the board') >= 0")
        h = self.history("conventions")[-1]
        self.assertEqual((h["action"], h["writer"], h["author"], h["host"]),
                         ("edit", "user", "you", "board"))
        self.assertEqual(json.loads(h["before"]),
                         {"title": "How changes are made here"})
        # The agent's rows of another entry keep their provenance.
        self.page("stale-lock")
        b.js("document.querySelector('.kb-history').open = true; true")
        lines = b.js("Array.from(document.querySelectorAll('.kb-history li')).map(function(l){return l.textContent})")
        self.assertTrue(lines[0].startswith("Added by a worker in Claude Code"), lines)
        prov = b.js("Array.from(document.querySelectorAll('.kb-attempt-prov')).map(function(l){return l.textContent})")
        self.assertIn("By a worker in Claude Code", prov[0])
        self.assertIn("task", prov[0])
        # No edit control for an attempt or an outcome, only corrections.
        acts = b.js("Array.from(document.querySelectorAll('.kb-attempt button')).map(function(x){return x.textContent})")
        self.assertTrue(set(acts) <= {"Correct outcome", "Record outcome",
                                      "Transcript", "Make pm merge survive a stale lock",
                                      "kb-task-1", "kb-task-2", "Second task"}, acts)

    def test_5_remove_with_undo_and_restore(self):
        b = self.b
        self.page("labels")
        b.click('[data-k="remove"]')
        b.wait("location.hash.indexOf('entry=') < 0 && document.querySelector('.kb .kb-list')")
        row = self.b.sql("SELECT removed FROM kb_entries WHERE slug='labels'")
        self.assertIsNotNone(row[0]["removed"])
        b.shot("kb-removed-undo-toast-1440-light")
        undo = b.js("(function(){var u=Array.from(document.querySelectorAll('button'))"
                    ".filter(function(x){return /^Undo/.test(x.textContent.trim()) && __qa.shown(x)})[0];"
                    "if(!u)return false;u.click();return true})()")
        self.assertTrue(undo, "no Undo button after Remove")
        b.wait("true", timeout=1)
        time.sleep(0.6)
        row = self.b.sql("SELECT removed FROM kb_entries WHERE slug='labels'")
        self.assertIsNone(row[0]["removed"])
        acts = [(h["action"], h["writer"], h["host"]) for h in self.history("labels")]
        self.assertEqual(acts[-2:], [("remove", "user", "board"),
                                     ("restore", "user", "board")])
        self.assertEqual(len(b.sql("SELECT a.id FROM kb_attempts a JOIN kb_entries e ON "
                                   "e.id=a.entry_id WHERE e.slug='labels'")), 2)

    # qa-bug-kb-checked-label-cli-board-disagree: fixed in fix-s15-kb
    def test_6_board_and_cli_agree_on_who_checked(self):
        """CLI (kb.check_label) and board (kb-attempts.js origin()) label
        the same outcomes differently: the PM's attempt recorded with its
        outcome (the brief's own pm/lead instruction) is "checked at
        review" in pm kb show and briefs but "Self-reported" on the board;
        a worker's outcome from another task is "self-reported" in the CLI
        and "Recorded by a worker in Claude Code" on the board."""
        from pmtool import kb
        self.page("labels")
        board = self.origin_labels()
        c = self.b.conn()
        try:
            e = kb.get_entry(c, PROJECT, "labels")
        finally:
            c.close()
        cli = [kb.check_label(a["outcomes"][0]) for a in e["attempts"]]
        # cddef65: "checked at review" / "self-reported" became claimed /
        # observed (kb.outcome_basis). The PM's attempt recorded with its
        # outcome in one command is a claim; the board's origin label is
        # the CLI's words, capitalised (kb-attempts.js origin()).
        # (qa-s19-tidy)
        self.assertEqual(cli[0], "claimed")
        self.b.shot("kb-origin-labels-1440-light")
        self.assertEqual(board, [x[:1].upper() + x[1:] for x in cli])

    # qa-bug-kb-checked-label-cli-board-disagree: fixed in fix-s15-kb
    def test_6b_confirmation_is_not_a_correction(self):
        """The PM's --correct with the same status is a confirmation
        (pm kb show: "failed (confirmed)", "Confirmed outcome"); the board's
        badge says "Failed (corrected)" and the box "Correction 1"."""
        self.page("stale-lock")
        badge = self.b.text("#kb-attempt-1 .kb-attempt-head .kb-status")
        self.assertNotIn("corrected", badge.lower())

    def test_7_spike_page_and_task_links(self):
        b = self.b
        self.page()
        b.click('[data-k="spikes"]')
        b.wait("document.querySelectorAll('.kb-row').length === 1")
        self.page("spike-store", theme="dark")
        heads = b.js("Array.from(document.querySelectorAll('.kb-entry h4')).map(function(h){return h.textContent})")
        self.assertIn("Decision", heads)
        self.assertIn("Full write-up", heads)
        b.shot("kb-spike-page-1440-dark")
        self.open_sheet("spike-store")
        b.wait("document.querySelector('.kb-sheet a[href*=\"entry=spike-store\"]')", timeout=10)
        b.js("document.querySelector('.kb-sheet').scrollIntoView({block:'center'}); true")
        b.settle(0.3)
        b.shot("kb-spike-task-sheet-1440-light")
        b.click('.kb-sheet a[href*="entry=spike-store"]')
        b.wait("document.querySelector('.kb-entry') && location.hash.indexOf('spike-store') >= 0")

    def test_8_page_absent_when_off(self):
        b = self.b
        env = dict(os.environ, HOME=str(b.tmp), PM_SECRETS="file",
                   PM_PLUGIN_TRUST="1")
        for k in L.AGENT_MARKERS:
            env.pop(k, None)
        L.refuse_real(env)

        def pm(*argv):
            master, slave = os.openpty()
            try:
                p = subprocess.run([sys.executable, L.PM, "-p", PROJECT] +
                                   list(argv), env=env, stdin=slave,
                                   capture_output=True, text=True, timeout=60,
                                   cwd=str(b.tmp))
            finally:
                os.close(slave)
                os.close(master)
            self.assertEqual(p.returncode, 0, p.stderr)
        pm("plugin", "disable", "kb", "--this-project")
        try:
            b.open("/", width=1440, theme="light", project=PROJECT)
            b.settle(1.0)
            self.assertFalse(b.js("!!Array.from(document.querySelectorAll('a')).filter(function(a){"
                                  "return a.getAttribute('href')==='/kb' && __qa.shown(a)})[0]"))
            status, _ = b.api("GET", "/api/x/kb/shop")
            self.assertEqual(status, 404)
            b.js("document.activeElement && document.activeElement.blur(); true")
            b.key("g")
            b.key("k")
            b.settle(0.6)
            self.assertNotEqual(b.js("location.pathname"), "/kb")
            b.shot("kb-off-board-1440-light")
        finally:
            pm("plugin", "enable", "kb")


if __name__ == "__main__":
    unittest.main()
