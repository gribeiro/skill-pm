"""QA of Sprint 11's board pages (qa-s11-board-pages): the Settings dialogs'
button order, the header words and the touch header, the Inbox follow-ups,
the Activity feed noise and the Inbox wording, the Requests panel for
requests the assistant already filed, the qa-fixes-s10-a auto-refresh
re-tests, the page matrix and the accessibility pass.

Drives headless Chrome over CDP against a BoardServer on a temp PM_DB (the
pages harness in scripts/qa/board_pages_qa.py with ``seed_s11``). The
request assistant is tests/fake_assistant.py (``fake_assistant=True``);
no model is called. Skips when Chrome is missing. Never touches the real
DB or the live board on port 8765; ``pm`` subprocesses get the temp PM_DB
and no PM_AGENT.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t . -p 'test_board_pages_s11.py'

Screenshots go to <tmp>/pm-qa-s11-pages/tests (kept after the run).
Tests marked expectedFailure are open bugs; each names its slug.
Report: docs/qa/sprint-11/board-pages.md.
"""

import contextlib
import json
import pathlib
import re
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_pages_qa as qa  # noqa: E402

bs = qa.bs
H = None
P = qa.PROJECT
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s11-pages" / "tests"


def setUpModule():
    global H
    if bs.find_chrome() is None:
        raise unittest.SkipTest(bs.chrome_missing_message())
    SHOTS.mkdir(parents=True, exist_ok=True)
    H = qa.Harness(out=SHOTS, extra_seed=qa.seed_s11, fake_assistant=True)
    H.__enter__()


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.__exit__(None, None, None)
        H = None


def pump(h=None):
    (h or H).js("0")


def press_enter(h):
    base = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13,
            "nativeVirtualKeyCode": 13}
    h.cdp.call("Input.dispatchKeyEvent", type="keyDown", text="\r",
               unmodifiedText="\r", **base)
    h.cdp.call("Input.dispatchKeyEvent", type="keyUp", **base)
    time.sleep(0.15)


def wait_until(fn, timeout=10.0, what="condition"):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = fn()
        if last:
            return last
        time.sleep(0.2)
    raise AssertionError("timed out waiting for %s (last %r)" % (what, last))


def click_text(h, text, scope="document"):
    """Click the first shown button whose text is ``text`` (a real click)."""
    sel = h.js("""(() => { const b = [...%s.querySelectorAll('button')].find(n =>
        n.textContent.trim() === %s && n.getBoundingClientRect().width > 0);
      if (!b) return null; b.dataset.qaClick = String(Date.now()); return b.dataset.qaClick; })()"""
               % (scope, json.dumps(text)))
    if not sel:
        raise AssertionError("no button %r" % text)
    h.click('[data-qa-click="%s"]' % sel)


def open_detail(slug):
    """Open a task's sheet even when its card isn't on the board (no
    sprint): the sheet's own opener, as the Inbox and command menu use."""
    H.js("import('/core.js').then(m => m.ui.openDetail(%s))" % json.dumps(P + "--" + slug))
    H.wait("document.getElementById('detail').open && (document.getElementById('detail-id')"
           ".textContent || '').includes(%s)" % json.dumps(slug), what="sheet " + slug)
    time.sleep(0.5)


def page_errors(h=None):
    return [e for e in (h or H).errors() if "favicon" not in e[1]]


class Base(unittest.TestCase):
    path = "/"

    def setUp(self):
        H.close_dialogs()
        H.goto(self.path, "1440", "light")
        H.errors()

    def tearDown(self):
        H.close_dialogs()

    def assertNoErrors(self):
        self.assertEqual(page_errors(), [], "page errors")


# ====================================================================== settings-dialogs-still-put-the-primary-button-fi

class SettingsDialogs(Base):
    """Every Settings dialog and confirm row reads Cancel/Close (and Test)
    first and the primary or confirming button last."""
    path = "/settings/models"

    def open_add(self):
        H.wait("!!document.getElementById('model-add')", what="Add a model")
        H.click("#model-add")
        H.wait("!document.querySelector('.model-form').hidden", what="model form")
        time.sleep(0.3)

    def actions(self):
        return H.js("[...document.querySelectorAll('.mf-actions button')].filter(b => b.getBoundingClientRect().width > 0)"
                    ".sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)"
                    ".map(b => b.textContent.trim())")

    def key_row(self):
        return H.js("""(() => { const i = [...document.querySelectorAll('.mf-keybox input[type=password]')]
            .find(n => n.getBoundingClientRect().width > 0); if (!i) return null;
          return [...i.parentElement.querySelectorAll('button')].filter(b => b.getBoundingClientRect().width > 0)
            .sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)
            .map(b => b.textContent.trim()); })()""")

    def test_model_form_add_close_then_add_model(self):
        self.open_add()
        self.assertEqual(self.actions(), ["Close", "Add model"])
        # A new model's key is saved with Add model: its key field has no
        # Cancel / Save key buttons (if it ever does: Cancel first).
        row = self.key_row()
        if row:
            self.assertEqual([b for b in row if b in ("Cancel", "Save key")], ["Cancel", "Save key"], row)
        H.shot("s11-model-form-add-1440-light")
        self.assertNoErrors()

    def test_model_form_edit_test_close_then_save(self):
        H.wait("!!document.querySelector('[data-k=\"edit:gpt-qa\"]')", what="Edit gpt-qa")
        H.click('[data-k="edit:gpt-qa"]')
        H.wait("(document.querySelector('.mf-actions .primary') || {}).textContent === 'Save changes'",
               what="edit form")
        self.assertEqual(self.actions(), ["Test", "Close", "Save changes"])
        # The saved key: Replace opens the key field with Cancel, then Save key.
        click_text(H, "Replace", "document.querySelector('.model-form')")
        wait_until(self.key_row, what="key field")
        row = self.key_row()
        self.assertEqual([b for b in row if b in ("Cancel", "Save key")], ["Cancel", "Save key"], row)
        H.shot("s11-model-form-key-1440-light")
        self.assertNoErrors()

    def test_every_settings_row_primary_last(self):
        """Every Settings section, with its forms and confirm rows open."""
        seen = []
        H.goto("/settings/models", "1440", "light")
        self.open_add()
        seen += qa.button_rows(H)
        H.key("Escape")
        H.goto("/settings/milestones", "1440", "light")
        H.wait("!!document.querySelector('.ms-add button.primary')", what="milestones")
        seen += qa.button_rows(H)
        click_text(H, "Edit", "document.getElementById('settings-milestones')")
        H.wait("!!document.querySelector('form.ms-edit')", what="milestone editor")
        seen += qa.button_rows(H)
        H.shot("s11-milestone-edit-1440-light")
        H.key("Escape")
        time.sleep(0.3)
        click_text(H, "Close", "document.getElementById('settings-milestones')")
        H.wait("!!document.querySelector('.ms-confirm')", what="close confirm")
        seen += qa.button_rows(H)
        H.shot("s11-milestone-close-confirm-1440-light")
        H.key("Escape")
        for path in ("/settings", "/settings/board", "/settings/server", "/settings/plugins"):
            H.goto(path, "1440", "light")
            seen += qa.button_rows(H)
        rows = {(r["row"], tuple(r["visual"])) for r in seen}
        print("settings button rows:", sorted(rows), file=sys.stderr)
        self.assertTrue(any("Add model" in r["visual"] for r in seen), seen)
        self.assertTrue(any("Close anyway" in r["visual"] for r in seen), seen)
        for r in seen:
            with self.subTest(row=r["row"], buttons=r["visual"]):
                self.assertEqual(r["visual"][-1:], r["confirm"][-1:], r)
                self.assertEqual(r["dom"], r["visual"], "DOM order differs from what shows: %r" % r)

    # Found by this QA: the Models list's Remove confirm reads "Remove,
    # Keep": the confirming button first, unlike every other Settings
    # confirm (milestones: Cancel, Close anyway; sprint updates: Cancel,
    # Delete) and the dialogs (primary last). Was an expectedFailure for
    # qa-bug-models-remove-confirm-order, fixed in 7235539 (mask-gaps-s11-b,
    # merged 2e6bb7b); marker removed by qa-s12-token-helpers.
    def test_model_remove_confirm_keep_then_remove(self):
        H.wait("!!document.querySelector('[data-k=\"remove:local-llama\"]')", what="Remove")
        H.click('[data-k="remove:local-llama"]')
        H.wait("!!document.querySelector('.model-confirm')", what="confirm row")
        row = H.js("[...document.querySelectorAll('.model-confirm button')]"
                   ".sort((a, b) => a.getBoundingClientRect().left - b.getBoundingClientRect().left)"
                   ".map(b => b.textContent.trim())")
        H.shot("s11-model-remove-confirm-1440-light")
        H.click('[data-k="no:local-llama"]')
        self.assertEqual(row, ["Keep", "Remove"])

    def test_dialog_order_at_every_width(self):
        for width, *_ in qa.WIDTHS:
            for theme in qa.THEMES:
                with self.subTest(width=width, theme=theme):
                    H.goto("/settings/models", width, theme)
                    self.open_add()
                    acts = H.js("[...document.querySelectorAll('.mf-actions button')].filter(b => b.getBoundingClientRect().width > 0)"
                                ".map(b => b.textContent.trim())")
                    self.assertEqual(acts, ["Close", "Add model"])
                    H.js("document.querySelector('.mf-actions').scrollIntoView({block: 'center'})")
                    time.sleep(0.2)
                    H.shot("s11-model-form-%s-%s" % (width, theme))
                    self.assertEqual(qa.layout_problems(H.layout(), width), [])
                    H.key("Escape")


class AskBoxTab(Base):
    """settings-dialogs item: Tab from Send stays inside the Ask box."""

    def where(self):
        return H.js("(() => { const a = document.activeElement; if (!a || a === document.body) return 'browser';"
                    " return a.closest('#ask') ? 'dialog:' + (a.id || a.textContent.trim().slice(0, 24)) :"
                    " 'page:' + (a.id || a.className); })()")

    def test_tab_and_shift_tab_stay_in_the_dialog(self):
        H.js("document.activeElement && document.activeElement.blur()")
        H.key("c")
        H.wait("document.getElementById('ask') && document.getElementById('ask').open", what="Ask box")
        H.type("Add a returns page")
        H.focus("#ask-send")
        fwd, back = [], []
        for _ in range(10):
            H.key("Tab")
            fwd.append(self.where())
        H.focus("#ask-send")
        for _ in range(10):
            H.key("Tab", "shift")
            back.append(self.where())
        print("Tab from Send:", fwd, "Shift+Tab:", back, file=sys.stderr)
        for seq in (fwd, back):
            self.assertEqual([s for s in seq if s.startswith("page")], [], seq)
            # The one stop outside a modal dialog is the browser's own UI
            # (<body> in headless Chrome); the next Tab is back inside.
            for i, s in enumerate(seq[:-1]):
                if s == "browser":
                    self.assertTrue(seq[i + 1].startswith("dialog"), seq)
        self.assertTrue(any(s == "dialog:ask-close" for s in fwd), fwd)
        H.shot("s11-ask-tab-1440-light")
        H.key("Escape")
        H.key("Escape")


# ====================================================================== header words, touch header

WORDS_JS = """(() => { const on = sel => { const l = document.querySelector(sel);
  return !!l && l.getBoundingClientRect().width > 2 && getComputedStyle(l).visibility !== 'hidden'; };
  return {triage: on('#triage-open .triage-open-text'), inbox: on('#inbox-open .inbox-label'),
          requests: on('#requests-toggle .requests-label')}; })()"""


class HeaderWords(Base):
    """Triage shows its word where Inbox and Requests do (1440 px with a
    mouse, 1600 px on touch); the three agree at 1280-1439 too
    (qa-bug-header-inbox-word-1280, fixed in c6a59c8)."""

    def words(self, width, touch, theme="light", path="/"):
        H.view_size(width, 900, theme, touch)
        H.goto(path)
        time.sleep(0.3)
        return H.js(WORDS_JS)

    # On the Board the row is full: the view links (Roadmap, Knowledge,
    # Insights, plugins') take room first, and one of the steps that makes
    # it is "the Inbox, Triage and Requests words (all three)"
    # (docs/design/direction.md, "View links first"; static/nav-room.js).
    # So on "/" at 1440-1599 the words may be gone, but always all three
    # together; on the pages without the pickers they show (updated by
    # qa-s18-tidy: seen gone on "/" at 1440 on cd18a64).
    def test_triage_word_at_1440(self):
        for theme in qa.THEMES:
            for path in ("/", "/settings", "/triage"):
                with self.subTest(theme=theme, path=path):
                    w = self.words(1440, False, theme, path)
                    if path == "/":
                        self.assertEqual(len(set(w.values())), 1, w)
                    else:
                        self.assertEqual(w, {"triage": True, "inbox": True, "requests": True})
        H.shot("s11-header-words-1440-mouse")

    def test_words_agree_at_every_width(self):
        for width, touch, want in ((1024, False, False), (1280, False, False), (1366, False, False),
                                   (1440, False, True), (1600, False, True),
                                   (1440, True, False), (1600, True, True)):
            with self.subTest(width=width, touch=touch):
                w = self.words(width, touch)
                H.shot("s11-header-words-%d-%s" % (width, "touch" if touch else "mouse"))
                # all three or none; never shown below their breakpoint
                self.assertEqual(len(set(w.values())), 1, w)
                if not want:
                    self.assertEqual(w, {"triage": False, "inbox": False, "requests": False})


class TouchHeader(Base):
    """plugin-test-depends-on-test-order-touch-header-w (2): with touch the
    header is one row, the same height at 1366, 1440 and 1600 px."""

    def test_same_height_one_row(self):
        for theme in qa.THEMES:
            for path in ("/", "/settings", "/inbox", "/triage"):
                heights = {}
                for width in (1366, 1440, 1600):
                    with self.subTest(theme=theme, path=path, width=width):
                        H.view_size(width, 900, theme, True)
                        H.goto(path)
                        time.sleep(0.3)
                        lay = H.layout()
                        heights[width] = lay["headerHeight"]
                        self.assertEqual(lay["headerRows"], 1, lay)
                        self.assertLessEqual(lay["overflowX"], 1)
                        if path == "/":
                            H.shot("s11-touch-header-%d-%s" % (width, theme))
                with self.subTest(theme=theme, path=path, heights=heights):
                    self.assertEqual(len(set(heights.values())), 1, heights)


# ====================================================================== inbox-follow-ups

class InboxFollowUps(Base):
    path = "/inbox"

    def sec(self, name):
        return H.js("(() => { const s = document.querySelector('.inbox-sec[data-section=%s]');"
                    " return s ? s.innerText : ''; })()" % name)

    def test_only_leaf_qa_bugs_show_as_qa_bugs(self):
        H.wait("!!document.querySelector('.inbox-row')", what="inbox rows")
        probs = self.sec("problems")
        H.shot("s11-inbox-qa-bugs-1440-light")
        for title in H.facts["s11"]["leaf_bugs"]:
            self.assertIn(title, probs)
        for title in H.facts["s11"]["parents"]:
            self.assertNotIn(title, H.js("document.querySelector('.inbox-view').innerText"))
        # A leaf bug that is done is resolved: counted in the summary line.
        for title in H.facts["s11"]["resolved_bugs"]:
            self.assertNotIn(title, probs)
        # The API agrees: a qa_bug item per leaf only.
        st, body = H.api("GET", "/api/inbox?project=" + P + "&limit=200")
        self.assertEqual(st, 200)
        bugs = sorted(i["title"] for i in body["items"] if i.get("kind") == "qa_bug")
        self.assertTrue(all(any(t in b for b in bugs) for t in H.facts["s11"]["leaf_bugs"]), bugs)
        self.assertFalse([b for b in bugs if any(p in b for p in H.facts["s11"]["parents"])], bugs)
        self.assertNoErrors()

    def open_summary(self):
        H.wait("!!document.querySelector('.inbox-other .inbox-row')", what="summary line")
        if H.attr(".inbox-other .inbox-row", "aria-expanded") != "true":
            H.click(".inbox-other .inbox-row")
        H.wait("!document.getElementById('inbox-other-text').hidden", what="summary open")

    def test_summary_counts_sprint_started(self):
        self.open_summary()
        text = H.text("#inbox-other-text")
        print("summary:", text, file=sys.stderr)
        self.assertRegex(text, r"\d+ sprints? started")
        self.assertIn("Open the Activity feed", text)
        # Sprint started has no item of its own (folded into the line).
        self.assertNotIn("Sprint started", H.js("[...document.querySelectorAll('.inbox-sec')].map(s => s.innerText).join('\\n')"))
        H.shot("s11-inbox-summary-1440-light")

    def test_sprint_closed_in_its_rollup_with_the_feed_wording(self):
        H.wait("!!document.querySelector('.inbox-row')", what="inbox rows")
        res = self.sec("results")
        m = re.search(r"Foundations closed: \d+ done[^\n]*", res)
        self.assertIsNotNone(m, res)
        # The feed's sentence for the same event (feed.js) starts the same.
        H.goto("/", "1440", "light")
        H.wait("!!document.querySelector('#activity .feed-row')", what="feed")
        feed = H.js("[...document.querySelectorAll('#activity .feed-row .feed-text')].map(n => n.textContent)")
        close = [t for t in feed if "Foundations closed" in t]
        if close:  # the rail shows the newest rows only
            self.assertTrue(m.group(0).startswith(close[0].strip()), (m.group(0), close))

    def test_activity_link_opens_the_feed(self):
        for width, theme in (("1440", "light"), ("1024", "dark"), ("390", "light")):
            with self.subTest(width=width, theme=theme):
                H.goto("/inbox", width, theme)
                self.open_summary()
                H.click("#inbox-other-text .inbox-activity")
                time.sleep(1.0)
                st = H.js("""(() => { const a = document.getElementById('activity'); const r = a.getBoundingClientRect();
                  const t = document.getElementById('activity-toggle');
                  return {path: location.pathname, search: location.search,
                          feedShown: r.width > 0 && r.left < innerWidth && r.right <= innerWidth + 1 &&
                                     getComputedStyle(a).visibility !== 'hidden',
                          rows: a.querySelectorAll('.feed-row').length,
                          toggle: t ? t.getAttribute('aria-expanded') : null,
                          project: (document.getElementById('project') || {}).value}; })()""")
                H.shot("s11-inbox-activity-link-%s-%s" % (width, theme))
                print("activity link:", width, st, file=sys.stderr)
                self.assertEqual(st["path"], "/")
                self.assertTrue(st["feedShown"], st)
                self.assertGreater(st["rows"], 0, st)
                H.close_dialogs()
                if width != "1440":
                    H.key("Escape")


# ====================================================================== more-activity-feed-noise-and-the-inbox-wording-d

class FeedNoise(Base):

    def rows(self):
        return H.js("[...document.querySelectorAll('#activity .feed-row')].map(n =>"
                    " [Number(n.dataset.ev), n.querySelector('.feed-text').textContent])")

    def top(self):
        return max([r[0] for r in self.rows()] or [0])

    def new_rows(self, since, wait=3.0):
        time.sleep(wait)
        return [r for r in self.rows() if r[0] > since]

    def test_triage_accept_and_duplicate_one_row_each(self):
        H.wait("!!document.querySelector('#activity .feed-row')", what="feed")
        since = self.top()
        st, item = H.api("POST", "/api/triage/" + P, {"title": "Coupon box too small",
                                                      "detail": "Seen at 390 px."})
        self.assertIn(st, (200, 201), item)
        self.new_rows(since, 2.5)
        since = self.top()
        st, out = H.api("POST", "/api/triage/%s/%s/accept" % (P, item["id"]), {"slug": "qa-coupon-box"})
        self.assertEqual(st, 200, out)
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, "triage accept: %r" % rows)
        self.assertRegex(rows[0][1], r"(?i)accepted")
        since = self.top()
        st, item2 = H.api("POST", "/api/triage/" + P, {"title": "Coupon box tiny", "detail": "Same."})
        self.new_rows(since, 2.5)
        since = self.top()
        st, out = H.api("POST", "/api/triage/%s/%s/duplicate" % (P, item2["id"]), {"task": "qa-coupon-box"})
        self.assertEqual(st, 200, out)
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, "triage duplicate: %r" % rows)
        H.shot("s11-feed-triage-1440-light")
        # The copied comment still shows in the task's thread.
        open_detail("qa-coupon-box")
        self.assertIn("Same.", H.text("#detail"))
        self.assertNoErrors()

    def test_no_push_or_gc_rows_push_failed_shows(self):
        from pmtool import db
        H.wait("!!document.querySelector('#activity .feed-row')", what="feed")
        since = self.top()
        with contextlib.closing(H.conn()) as c:
            tid = db.get_task(c, P, "qa-git-branch")["id"]
            db.log_event(c, P, "merge", tid, {"branch": "pm/qa-git-branch", "base": "main",
                                              "merge_sha": "abcdef123456", "tests": {"returncode": 0}})
            db.log_event(c, P, "push", tid, {"branch": "main", "merge_sha": "abcdef123456", "remote": "origin"})
            db.log_event(c, P, "gc", None, {"removed": ["pm/qa-git-branch"]})
            c.commit()
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, "merge + push + gc: %r" % rows)
        self.assertNotRegex(rows[0][1], r"(?i)push")
        since = self.top()
        with contextlib.closing(H.conn()) as c:
            db.log_event(c, P, "push_failed", None, {"branch": "main", "remote": "origin",
                                                     "merge_sha": "abcdef123456", "error": "rejected"})
            c.commit()
        rows = self.new_rows(since)
        self.assertEqual(len(rows), 1, rows)
        self.assertIn("Push of main to origin failed", rows[0][1])
        since = self.top()
        with contextlib.closing(H.conn()) as c:
            db.log_event(c, P, "push_resumed", None, {"after": rows[0][0]})
            c.commit()
        rows = self.new_rows(since)
        self.assertEqual([r[1].strip() for r in rows], ["Auto-push resumed"])
        H.shot("s11-feed-push-1440-light")
        self.assertNoErrors()

    def test_inbox_wording_equals_the_feeds(self):
        """The newest event's sentence on an Inbox item reads as the feed's
        row for the same event: a request filed into tasks, closed as
        planned, the PM's reply, and a sprint change (re-test of
        qa-bug-inbox-sprint-change-wording, fixed in 12df0f7)."""
        from pmtool import db, requests_store
        with contextlib.closing(H.conn()) as c:
            r = requests_store.add_request(c, P, "Add a size guide")
        qa.run_pm(H, P, "request", "close", str(r["id"]), "--status", "planned")
        qa.run_pm(H, P, "request", "reply", str(r["id"]), "Planned as qa-size-guide.")
        # A task sent to you and moved between sprints whose names say
        # "Sprint" in one write: the Inbox item's sentence is that event's.
        with contextlib.closing(H.conn()) as c:
            for name in ("Sprint 41", "Sprint 42"):
                if not c.execute("SELECT 1 FROM sprints WHERE project = ? AND name = ?",
                                 (P, name)).fetchone():
                    db.add_sprint(c, P, name)
            if not db.get_task(c, P, "qa-sprint-move"):
                db.add_task(c, P, "qa-sprint-move", "Move me between sprints",
                            owner="worker", sprint="Sprint 41")
            db.update_task(c, P, "qa-sprint-move", owner="you", sprint="Sprint 42")
            c.commit()
        H.goto("/inbox", "1440", "light")
        H.wait("!!document.querySelector('.inbox-row')", what="inbox")
        time.sleep(1.0)
        inbox = H.js("[...document.querySelectorAll('.inbox-item')].map(li => ({id: li.dataset.id,"
                     " title: (li.querySelector('.inbox-title') || {}).innerText || '',"
                     " summary: (li.querySelector('.inbox-summary') || {}).innerText || ''}))")
        H.goto("/", "1440", "light")
        H.wait("!!document.querySelector('#activity .feed-row')", what="feed")
        time.sleep(1.0)
        feed = [t.strip() for t in H.js(
            "[...document.querySelectorAll('#activity .feed-row .feed-text')].map(n => n.textContent)")]
        req = [i for i in inbox if "Add a size guide" in i["title"]]
        moved = [i for i in inbox if "Move me between sprints" in i["title"]]
        print("inbox:", req, moved, "feed:", feed[:6], file=sys.stderr)
        self.assertTrue(req, inbox)
        # The request item adds whether the PM picked it up (". The PM
        # replied", the-pm-can-miss-board-requests): the sentence before it
        # is the feed's.
        want = "The PM replied to request %d" % r["id"]
        self.assertTrue(req[0]["summary"].startswith(want), req)
        self.assertIn(want, feed)
        self.assertTrue(moved, inbox)
        self.assertIn("Sprint 41 → Sprint 42", moved[0]["summary"])
        self.assertNotIn("sprint Sprint 41", moved[0]["summary"])
        self.assertIn(moved[0]["summary"].strip(), feed)

    def test_sheet_has_no_run_transcript_rows(self):
        with contextlib.closing(H.conn()) as c:
            kinds = [r[0] for r in c.execute(
                "SELECT kind FROM events e JOIN tasks t ON t.id = e.task_id WHERE t.slug = ?",
                ("qa-transcript-outside",)).fetchall()]
        self.assertIn("run_transcript", kinds)
        for slug in ("qa-transcript-outside", "qa-transcript-kept"):
            H.goto("/", "1440", "light")
            open_detail(slug)
            H.wait("document.querySelectorAll('#detail-events li').length > 0", what="sheet events")
            text = H.text("#detail-events")
            title = H.text("#detail-title") or ""
            self.assertNotRegex(text.replace(title, "<title>"), r"(?i)transcript", (slug, text))
            H.close_dialogs()


# ====================================================================== the-pm-can-miss-board-requests-the-assistant-alr

class RequestsPanel(Base):
    """A request the assistant turned into tasks (or an instruction, or a
    failure) shows "The PM hasn't picked this up yet" in the Requests
    panel until the PM replies or closes it (since request-wait-on-board:
    "Waiting for the PM for N min"; the Inbox keeps the old words)."""

    @classmethod
    def file(cls, body):
        st, r = H.api("POST", "/api/requests", {"project": P, "body": body})
        assert st in (200, 201), (st, r)
        rid = (r.get("request") or r).get("id")
        end = time.monotonic() + 40
        while time.monotonic() < end:
            st, v = H.api("GET", "/api/requests/%s/%s" % (P, rid))
            if v.get("phase") not in ("running", "sent"):
                return rid, v
            time.sleep(0.5)
        raise AssertionError("assistant still running on %s: %r" % (rid, v))

    def panel_rows(self):
        return H.js("[...document.querySelectorAll('#requests-panel .req-row')].map(b => ({key: b.dataset.key,"
                    " tone: b.dataset.tone, text: b.innerText.replace(/\\s+/g, ' ')}))")

    def open_panel(self, width="1440", theme="light"):
        H.close_dialogs()
        H.goto("/", width, theme)
        H.wait("!document.getElementById('requests-toggle').hidden", what="Requests button")
        if width == "390":
            H.js("document.getElementById('requests-toggle').click()")
        else:
            H.click("#requests-toggle")
        H.wait("!document.getElementById('requests-panel').hidden", what="panel")
        time.sleep(1.0)

    def row(self, rid):
        return [r for r in self.panel_rows() if r["key"] == "%s/%s" % (P, rid)]

    def pm_list_open(self):
        out = qa.run_pm(H, P, "request", "list", "--open")
        reqs = out.get("requests", out) if isinstance(out, dict) else out
        return {r["id"] for r in reqs}

    def test_filed_tasks_waits_until_the_pm_replies(self):
        rid, v = self.file("Add a returns page")
        self.assertEqual(v["request"]["status"], "planned", v["request"])
        self.assertTrue(v["tasks"], v)
        self.assertEqual(v["pm_heard"], "waiting")
        self.open_panel()
        row = self.row(rid)
        H.shot("s11-requests-planned-waiting-1440-light")
        self.assertTrue(row, self.panel_rows())
        self.assertIn("Waiting for the PM for", row[0]["text"])
        self.assertIn(rid, self.pm_list_open())
        # The Inbox item says it too.
        H.goto("/inbox", "1440", "light")
        H.wait("!!document.querySelector('.inbox-row')", what="inbox")
        self.assertIn("The PM hasn't picked this up yet", H.js("document.querySelector('.inbox-view').innerText"))
        # The PM replies: the panel says so, it stops waiting.
        qa.run_pm(H, P, "request", "reply", str(rid), "Thanks, I'll start it after the current sprint.")
        self.open_panel()
        row = wait_until(lambda: [r for r in self.row(rid) if "The PM replied" in r["text"]],
                         timeout=15, what="The PM replied")
        self.assertNotIn("Waiting for the PM", row[0]["text"])
        self.assertNotIn(rid, self.pm_list_open())
        H.shot("s11-requests-replied-1440-light")
        self.assertNoErrors()

    def test_instruction_waits_until_closed(self):
        rid, v = self.file("Pause the export work [instruction]")
        self.assertEqual(v["pm_heard"], "waiting", v)
        self.open_panel()
        self.assertIn("Waiting for the PM for", self.row(rid)[0]["text"])
        self.assertIn(rid, self.pm_list_open())
        qa.run_pm(H, P, "request", "close", str(rid), "--status", "answered")
        self.open_panel()
        wait_until(lambda: [r for r in self.row(rid) if "Waiting for the PM" not in r["text"]],
                   timeout=15, what="not waiting after close")
        self.assertNotIn(rid, self.pm_list_open())

    def test_failed_waits_and_counts(self):
        rid, v = self.file("Something [crash]")
        self.assertEqual(v["phase"], "failed", v["phase"])
        self.open_panel()
        row = self.row(rid)[0]
        self.assertIn("Waiting for the PM for", row["text"])
        self.assertEqual(row["tone"], "failed")
        self.assertIn(rid, self.pm_list_open())
        self.assertTrue(H.js("!document.querySelector('#requests-toggle .count').hidden"))
        H.shot("s11-requests-failed-1440-light")
        qa.run_pm(H, P, "request", "ack", str(rid))

    def test_panel_at_every_width(self):
        for width, *_ in qa.WIDTHS:
            for theme in qa.THEMES:
                with self.subTest(width=width, theme=theme):
                    if width == "390":
                        # Phones: Requests lives on the Ask the PM button.
                        H.goto("/", width, theme)
                        lab = H.attr("#new-task-fab", "aria-label") or ""
                        self.assertTrue(lab.startswith("Ask the PM"), lab)
                        H.shot("s11-requests-phone-%s" % theme)
                        continue
                    self.open_panel(width, theme)
                    H.shot("s11-requests-panel-%s-%s" % (width, theme))
                    lay = H.js("""(() => { const p = document.getElementById('requests-panel').getBoundingClientRect();
                      return {left: p.left, right: p.right, bottom: p.bottom, w: innerWidth, h: innerHeight}; })()""")
                    self.assertGreaterEqual(lay["left"], -1, lay)
                    self.assertLessEqual(lay["right"], lay["w"] + 1, lay)
                    self.assertEqual(qa.layout_problems(H.layout(), width), [])
                    H.key("Escape")


# ====================================================================== qa-fixes-s10-a re-tests

class AutoRefreshRetest(unittest.TestCase):
    """qa-bug-auto-refresh-idle-blocked-by-sprint-combo and
    qa-bug-reload-button-inert-under-sheet, fixed in qa-fixes-s10-a
    (973c47a): the idle reload on every page, typed text, and the Reload
    note inside every modal dialog."""

    def test_idle_pages_are_safe_to_reload(self):
        # Scripts fill these pages' fields (the Sprint combobox, the search
        # restored from the URL, Settings forms from the server): none of
        # that is typed text.
        for path in ("/", "/?q=shipping", "/settings", "/settings/models", "/settings/board",
                     "/settings/milestones", "/triage", "/inbox", "/squads"):
            with self.subTest(path=path):
                H.close_dialogs()
                H.goto(path, "1440", "light")
                H.js("document.activeElement && document.activeElement.blur()")
                time.sleep(4.6)
                self.assertEqual(H.js("window.pmBoardRefresh.safeReason()"), "", path)

    def test_typed_text_counts_until_emptied(self):
        # Settings > Milestones' Add form keeps its text until submitted
        # (a Project field saves on change, which also stops it counting).
        H.close_dialogs()
        H.goto("/settings/milestones", "1440", "light")
        H.wait("!!document.getElementById('ms-add-name')", what="name field")
        H.focus("#ms-add-name")
        H.type("Typed, not saved")
        H.js("document.activeElement.blur()")
        time.sleep(4.6)
        self.assertEqual(H.js("window.pmBoardRefresh.safeReason()"), "typed")
        # Emptied: no longer counts.
        H.focus("#ms-add-name")
        H.js("document.execCommand('selectAll')")
        H.key("Backspace")
        H.js("document.activeElement.blur()")
        time.sleep(4.6)
        self.assertEqual(H.js("document.getElementById('ms-add-name').value"), "")
        self.assertEqual(H.js("window.pmBoardRefresh.safeReason()"), "")
        # A Project field: typed, then saved on change: no longer counts.
        H.goto("/settings", "1440", "light")
        H.wait("!!document.getElementById('set-goal')", what="goal field")
        H.js("(() => { const f = document.getElementById('set-goal'); f.focus();"
             " f.setSelectionRange(f.value.length, f.value.length); })()")
        H.type(" and more")
        H.js("document.activeElement.blur()")
        time.sleep(4.6)
        self.assertEqual(H.js("window.pmBoardRefresh.safeReason()"), "")

    def test_reload_note_inside_every_modal(self):
        cs = qa.CopyServer(H.tmp, H.db_file)
        script = H.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=qa.REFRESH_TIMING)["identifier"]
        hit = """(() => { const b = document.querySelector('.refresh-ready button'); if (!b) return null;
          const r = b.getBoundingClientRect(); const d = b.closest('dialog');
          return {hit: document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2) === b,
                  host: d ? d.id : 'body', focused: document.activeElement === b,
                  text: document.querySelector('.refresh-ready').innerText}; })()"""
        # For each modal: open it, restart the server with a new build, look
        # at the note, then close it: the idle page reloads itself.
        openers = (("detail", lambda: H.open_task("qa-comments")),
                   ("cmdk", lambda: H.key("k", "ctrl")),
                   ("create", lambda: H.js("document.querySelector('.lane-add').click()")),
                   ("ask", lambda: (H.js("document.activeElement && document.activeElement.blur()"),
                                    H.key("c"))))
        facts = {}
        try:
            cs.start()
            H.view("1440", "light")
            H.cdp.call("Page.navigate", url=cs.url + "/?project=" + P)
            H.wait_rendered()
            for n, (dlg, opener) in enumerate(openers, 1):
                H.wait("!!document.querySelector('.lane-add') && document.readyState === 'complete'",
                       timeout=20, what="board before " + dlg)
                time.sleep(0.8)
                H.js("window.__qaMarker = %d" % n)
                opener()
                H.wait("document.getElementById(%s) && document.getElementById(%s).open"
                       % (json.dumps(dlg), json.dumps(dlg)), what=dlg)
                cs.touch_static(20 + n)
                cs.stop()
                cs.start()
                H.wait("!!document.querySelector('.refresh-ready')", timeout=20, what="note in " + dlg)
                time.sleep(0.8)
                f = H.js(hit) or {}
                f["reloaded_while_open"] = H.js("window.__qaMarker !== %d" % n)
                H.shot("s11-reload-note-%s-1440-light" % dlg)
                if dlg == "detail":
                    reached = False
                    for _ in range(60):
                        H.key("Tab")
                        if H.js("document.activeElement === document.querySelector('.refresh-ready button')"):
                            reached = True
                            break
                    f["tab_reaches"] = reached
                    H.focus("#detail-notes")
                    H.type(" typed, not saved")
                    time.sleep(1.2)
                    f["warn_typed"] = H.text(".refresh-ready")
                    H.shot("s11-reload-note-typed-1440-light")
                    H.js("(() => { const t = document.getElementById('detail-notes');"
                         " t.value = t.value.replace(' typed, not saved', '');"
                         " t.dispatchEvent(new Event('input', {bubbles: true})); })()")
                if dlg == "ask":
                    H.type("draft kept across the reload")
                    time.sleep(1.2)
                    f["draft_note"] = H.text(".refresh-ready")
                    H.click(".refresh-ready button")
                    try:
                        H.wait("window.__qaMarker !== %d" % n, timeout=10)
                        f["button_reloads"] = True
                    except qa.QAError:
                        f["button_reloads"] = False
                    H.js("sessionStorage.clear()")
                else:
                    H.key("Escape")
                    H.js("document.activeElement && document.activeElement.blur()")
                    try:
                        H.wait("window.__qaMarker !== %d && document.readyState === 'complete'" % n,
                               timeout=15)
                        f["idle_reload_after_close"] = True
                    except qa.QAError:
                        f["idle_reload_after_close"] = False
                        f["reason"] = H.js("window.pmBoardRefresh.safeReason()")
                        H.close_dialogs()
                        H.cdp.call("Page.reload")
                    H.wait_rendered()
                # A board write from this page works against the restarted
                # server (it has a new write token).
                f["write_after_restart"] = H.js(
                    "import('/api.js').then(m => m.api('POST', '/api/secret-check',"
                    " {text: 'plain words'})).then(() => 'ok', e => 'refused ' + e.status)")
                facts[dlg] = f
            # (requests made while the server was down for its restart fail:
            # that is the restart, not a page error. Since mask-gaps-s11-b,
            # 2e6bb7b, the restarted server has a new write token, so the
            # first write the page sends with the old one (the secret check
            # of the typed text) is refused with 403 by design and api.js
            # retries it with the new token: the browser logs that 403. The
            # retry working is checked by write_after_restart.)
            facts["errors"] = [e for e in H.errors() if "favicon" not in e[1]
                               and "ERR_CONNECTION_REFUSED" not in e[1]
                               and not re.search(r"status of 403 \(Forbidden\) "
                                                 r"http://127\.0\.0\.1:\d+/api/", e[1])]
        finally:
            H.cdp.call("Page.removeScriptToEvaluateOnNewDocument", identifier=script)
            cs.stop()
            with contextlib.suppress(Exception):
                H.js("sessionStorage.clear()")
                H.goto("/", "1440", "light")
        print("reload note:", json.dumps(facts, indent=1), file=sys.stderr)
        for dlg, _ in openers:
            with self.subTest(dialog=dlg):
                f = facts.get(dlg) or {}
                self.assertEqual(f.get("host"), dlg, f)
                self.assertTrue(f.get("hit"), f)
                self.assertFalse(f.get("focused"), "the note took the focus: %r" % f)
                self.assertFalse(f.get("reloaded_while_open"), f)
                self.assertEqual(f.get("write_after_restart"), "ok", f)
                if dlg != "ask":
                    self.assertTrue(f.get("idle_reload_after_close"), f)
        self.assertTrue(facts["detail"]["tab_reaches"])
        self.assertIn("Reloading now loses the text you typed.", facts["detail"]["warn_typed"] or "")
        self.assertNotIn("loses the text", facts["ask"]["draft_note"] or "")
        self.assertTrue(facts["ask"]["button_reloads"])
        self.assertEqual(facts["errors"], [])


# ====================================================================== matrix

class PageMatrixS11(unittest.TestCase):
    """Every page (Sprint 9's, Settings > Board, and the Inbox, Milestones
    and Server pages) x 390/1024/1440 x light/dark."""

    def setUp(self):
        H.close_dialogs()

    def test_pages(self):
        rows = qa.probe_matrix(H, pages=qa.PAGES + qa.S10_PAGES + qa.S11_PAGES)
        bad = {}
        for r in rows:
            probs = qa.layout_problems(r["layout"], r["width"])
            errs = [e for e in r["errors"] if "favicon" not in e[1]]
            if probs or errs:
                bad["%s %s %s" % (r["page"], r["width"], r["theme"])] = probs + errs
        print("matrix: %d rows, %d with problems" % (len(rows), len(bad)), file=sys.stderr)
        self.assertEqual(bad, {})

    def test_dialog_states(self):
        bad = {}
        for width, *_ in qa.WIDTHS:
            for theme in qa.THEMES:
                for name, path, open_js, ready in (
                        ("ask", "/", "innerWidth < 641 ? document.getElementById('new-task-fab').click() :"
                                     " import('/core.js').then(m => m.ui.openAsk({}))",
                         "document.getElementById('ask') && document.getElementById('ask').open"),
                        ("model-form", "/settings/models", "document.getElementById('model-add').click()",
                         "!document.querySelector('.model-form').hidden"),
                        ("milestone-edit", "/settings/milestones",
                         "[...document.querySelectorAll('#settings-milestones button')].find(b => b.textContent.trim() === 'Edit').click()",
                         "!!document.querySelector('form.ms-edit')")):
                    key = "%s %s %s" % (name, width, theme)
                    H.close_dialogs()
                    H.goto(path, width, theme)
                    H.errors()
                    try:
                        H.wait("!!document.querySelector('header.top')", what="page")
                        time.sleep(0.4)
                        H.js(open_js)
                        H.wait(ready, what=key)
                    except (qa.QAError, bs.ShotError) as e:
                        bad[key] = ["did not open: %s" % e]
                        continue
                    time.sleep(0.4)
                    H.shot("s11-state-%s-%s-%s" % (name, width, theme))
                    probs = qa.layout_problems(H.layout(), width)
                    errs = page_errors()
                    if probs or errs:
                        bad[key] = probs + errs
        self.assertEqual(bad, {})


# ====================================================================== accessibility

class AccessibilityS11(Base):

    def walk(self, n=60, stop=None):
        seq = []
        for _ in range(n):
            H.key("Tab")
            f = H.focused()
            f["id"] = H.js("(document.activeElement || {}).id || ''")
            seq.append(f)
            if stop and stop(f):
                break
        return seq

    def test_model_form_tab_order(self):
        H.goto("/settings/models", "1440", "light")
        H.wait("!!document.getElementById('model-add')", what="Add")
        H.click("#model-add")
        H.wait("!document.querySelector('.model-form').hidden", what="form")
        time.sleep(0.3)
        seq = self.walk(40, stop=lambda f: f["name"] == "Add model")
        names = [f["name"] for f in seq]
        print("model form Tab:", names, file=sys.stderr)
        self.assertIn("Add model", names)
        self.assertLess(names.index("Close"), names.index("Add model"))
        self.assertEqual([f["desc"] for f in seq if f["desc"] == "body"], [])
        self.assertEqual([f["desc"] for f in seq if not f["ring"]], [], "no focus ring")
        missing, _ = qa.ax_problems(H)
        self.assertEqual(missing, [])
        # Escape closes the form and gives focus back to Add a model.
        H.key("Escape")
        time.sleep(0.3)
        self.assertTrue(H.js("document.querySelector('.model-form').hidden"))
        self.assertEqual(H.js("document.activeElement.id"), "model-add")

    def test_milestones_keyboard(self):
        H.goto("/settings/milestones", "1440", "light")
        H.wait("!!document.querySelector('.ms-add button.primary')", what="milestones")
        missing, roles = qa.ax_problems(H)
        self.assertEqual(missing, [])
        H.js("[...document.querySelectorAll('#settings-milestones button')].find(b => b.textContent.trim() === 'Edit').focus()")
        press_enter(H)
        H.wait("!!document.querySelector('form.ms-edit')", what="editor")
        self.assertEqual(H.js("document.activeElement.closest('form.ms-edit') ? 'in' : 'out'"), "in")
        H.key("Escape")
        H.wait("!document.querySelector('form.ms-edit')", what="editor closed")
        self.assertEqual(H.js("document.activeElement.dataset.action"), "edit")

    def test_requests_panel_keyboard_and_ax(self):
        H.goto("/", "1440", "light")
        H.wait("!document.getElementById('requests-toggle').hidden", what="Requests")
        H.focus("#requests-toggle")
        press_enter(H)
        H.wait("!document.getElementById('requests-panel').hidden", what="panel")
        time.sleep(0.8)
        self.assertEqual(H.attr("#requests-toggle", "aria-expanded"), "true")
        first = H.focused()
        self.assertTrue(first["inView"] and first["name"], first)
        self.assertTrue(H.js("document.getElementById('requests-panel').contains(document.activeElement)"))
        # Tab moves through the panel's rows (it is a disclosure, not a
        # modal: past its last row Tab goes on to the page, and Escape
        # works from inside the panel).
        seq = self.walk(3)
        self.assertEqual([f["desc"] for f in seq if f["desc"] == "body"], [])
        print("requests panel Tab:", [(f["desc"], f["name"]) for f in seq], file=sys.stderr)
        H.js("document.querySelector('#requests-panel .req-row, #requests-panel .primary').focus()")
        missing, roles = qa.ax_problems(H)
        self.assertEqual(missing, [])
        ax = [((n.get("role") or {}).get("value"), ((n.get("name") or {}).get("value") or ""))
              for n in H.ax_nodes() if not n.get("ignored")]
        self.assertIn(("region", "Requests"), ax)
        self.assertTrue(any(r == "button" and n.startswith("Requests") for r, n in ax), ax)
        H.key("Escape")
        time.sleep(0.3)
        self.assertTrue(H.js("document.getElementById('requests-panel').hidden"))
        self.assertEqual(H.js("document.activeElement.id"), "requests-toggle")
        self.assertEqual(H.attr("#requests-toggle", "aria-expanded"), "false")

    def test_ax_every_s11_page(self):
        bad = {}
        for name, path in qa.S11_PAGES + (("settings-models", "/settings/models"),):
            H.goto(path, "1440", "light")
            missing, roles = qa.ax_problems(H)
            if missing:
                bad[name] = missing
            self.assertIn("main", roles, name)
        self.assertEqual(bad, {})

    def test_tab_order_inbox_and_milestones(self):
        for path in ("/inbox", "/settings/milestones"):
            with self.subTest(path=path):
                H.goto(path, "1440", "light")
                seq = qa.tab_walk(H, 30)
                cut = next((i for i, f in enumerate(seq) if f["desc"] == "body"), len(seq))
                if cut < len(seq) - 1:  # past the last control: the wrap
                    self.assertNotEqual(seq[cut + 1]["desc"], "body")
                seq = seq[:cut]
                self.assertGreater(len(seq), 8)
                self.assertEqual([f["desc"] for f in seq if not f.get("name")], [], "unnamed")
                # A date field takes several Tab stops (day, month, year, the
                # calendar button inside it); its ring shows on the field
                # (probe: tabto), so an element counts once, ringed if any
                # of its stops was.
                ringed = {f["desc"] for f in seq if f.get("ring")}
                self.assertEqual(sorted({f["desc"] for f in seq} - ringed), [], "no ring")

    def test_contrast_both_themes(self):
        r = qa.contrast_check()
        print("contrast:", r["summary"], "light", r["light"], "dark", r["dark"], file=sys.stderr)
        self.assertEqual(r["rc"], 0, r["summary"])
        self.assertEqual(r["fails"], [])
        self.assertGreater(r["light"], 0)
        self.assertGreater(r["dark"], 0)


if __name__ == "__main__":
    unittest.main()
