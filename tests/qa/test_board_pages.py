"""QA of Sprint 9: board pages, plugins UI and accessibility.

Drives headless Chrome over CDP against a BoardServer on a temp PM_DB (see
scripts/qa/board_pages_qa.py for the harness, the seeded data and the
sample plugin). Skips when Chrome is missing. Never touches the real DB or
the live board on port 8765.

Run from the repo root:
    python3 -m unittest discover -s tests/qa -t .

Screenshots go to <tmp>/pm-qa-s9-pages/tests (kept after the run).
Tests marked expectedFailure are known bugs; each names its bug slug.

Sprint 10 QA (qa-s10-board-pages) re-ran this whole file on main 87ef55d:
the harness sets the last project with the prefs API (board-prefs-server
removed the localStorage key), fixed bugs lost their expectedFailure, and
Sprint 10's own checks are in test_board_pages_s10.py.
"""

import json
import os
import pathlib
import sys
import tempfile
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))

import board_pages_qa as qa  # noqa: E402

bs = qa.bs
H = None
SHOTS = pathlib.Path(tempfile.gettempdir()) / "pm-qa-s9-pages" / "tests"


def setUpModule():
    global H
    if bs.find_chrome() is None:
        raise unittest.SkipTest(bs.chrome_missing_message())
    SHOTS.mkdir(parents=True, exist_ok=True)
    H = qa.Harness(out=SHOTS)
    H.__enter__()


def tearDownModule():
    global H
    if H is not None:
        for note in H.notes + [("native dialog", d) for d in H.cdp.dialogs]:
            print("note:", note, file=sys.stderr)
        H.__exit__(None, None, None)
        H = None


def q(sql, *args):
    conn = H.conn()
    try:
        return [dict(r) for r in conn.execute(sql, args).fetchall()]
    finally:
        conn.close()


def task_row(slug):
    rows = q("SELECT * FROM tasks WHERE id = ?", "%s--%s" % (qa.PROJECT, slug))
    return rows[0] if rows else None


def wait_text(sel, needle, timeout=10.0):
    return H.wait("(() => { const e = document.querySelector(%s); return !!e && "
                  "e.innerText.includes(%s); })()" % (json.dumps(sel), json.dumps(needle)),
                  timeout=timeout, what="%s to contain %r" % (sel, needle))


def set_value(sel, value):
    """Focus a field, select its text and type over it (real key input)."""
    H.focus(sel)
    H.js("(() => { const e = document.querySelector(%s); e.select && e.select(); })()"
         % json.dumps(sel))
    H.key("Backspace")
    H.type(value)


class Base(unittest.TestCase):
    path = "/"

    def setUp(self):
        H.close_dialogs()
        H.goto(self.path, "1440", "light")
        H.errors()

    def tearDown(self):
        H.close_dialogs()

    def assertNoErrors(self):
        # Sprint 9 let a 404 from /api/transcript through (the sheet asked it
        # for tasks without runs); fixed in qa-fixes-s9-b (53ef29c,
        # detail-sheet-logs-a-404-console-error-for-every), so Sprint 10 QA
        # counts it as an error again.
        errs = [e for e in H.errors() if "favicon" not in e[1]]
        self.assertEqual(errs, [], "page errors")

    def assertLayoutOk(self, width):
        self.assertEqual(qa.layout_problems(H.layout(), width), [])


# ---------------------------------------------------------------- settings

class TestBoardSettings(Base):
    path = "/settings"

    def test_project_field_saves_with_event(self):
        self.assertTrue(H.visible("#set-base"))
        set_value("#set-base", "develop")
        H.key("Enter")
        H.wait("(() => { const r = document.getElementById('set-base')"
               ".closest('.settings-field'); return r.querySelector('.settings-state')"
               ".textContent === 'Saved'; })()", what="Saved")
        self.assertEqual(q("SELECT base FROM projects WHERE name = ?",
                           qa.PROJECT)[0]["base"], "develop")
        ev = q("SELECT kind, data FROM events WHERE project = ? AND data LIKE "
               "'%local-board%' ORDER BY id DESC LIMIT 1", qa.PROJECT)
        self.assertTrue(ev, "no event with source local-board")
        self.assertIn("develop", ev[0]["data"])
        H.shot("settings-saved-1440-light")
        self.assertNoErrors()
        # Back to main: gitlinks compares branches with the base.
        set_value("#set-base", "main")
        H.key("Enter")
        H.wait("(() => { const r = document.getElementById('set-base')"
               ".closest('.settings-field'); return r.querySelector('.settings-state')"
               ".textContent === 'Saved'; })()", what="Saved main")

    def test_invalid_value_shows_inline_error(self):
        before = q("SELECT max_workers FROM projects WHERE name = ?",
                   qa.PROJECT)[0]["max_workers"]
        set_value("#set-max-workers", "0")
        H.key("Enter")
        H.wait("!document.getElementById('set-max-workers-err').hidden",
               what="inline error")
        self.assertEqual(H.attr("#set-max-workers", "aria-invalid"), "true")
        self.assertTrue(H.text("#set-max-workers-err"))
        self.assertEqual(q("SELECT max_workers FROM projects WHERE name = ?",
                           qa.PROJECT)[0]["max_workers"], before)
        H.shot("settings-error-1440-light")

    def test_risky_switches_say_what_they_do(self):
        for key in ("auto-push", "auto-merge"):
            help_ = H.text("#set-%s-help" % key)
            self.assertTrue(help_ and help_.startswith("On:"), help_)

    def test_reached_by_gear_and_g_s(self):
        H.goto("/", "1440", "light")
        H.click("#settings-open")
        H.wait("location.pathname.startsWith('/settings')", what="gear -> settings")
        H.goto("/", "1440", "light")
        H.js("document.activeElement && document.activeElement.blur()")
        H.key("g")
        H.key("s")
        H.wait("location.pathname.startsWith('/settings')", what="G S -> settings")

    def test_server_section_read_only_facts(self):
        H.goto("/settings/server", "1440", "light")
        wait_text(".settings-facts", "Database")
        txt = H.text(".settings-facts")
        self.assertIn(str(H.db_file), txt)
        self.assertIn(str(H.srv.port), txt)
        self.assertFalse(H.js("!!document.querySelector('.settings-facts input')"))

    # Was expectedFailure for qa-bug-settings-board-no-density; fixed by
    # settings-gaps (f19fb8d) and board-prefs-server (d02899f). Sprint 10
    # QA: the old selector '[data-section=board]' matched the Settings nav
    # link (text "Board"), not the section, so it never saw the density
    # control; the check now looks at the controls themselves.
    def test_board_section_has_density(self):
        H.goto("/settings/board", "1440", "light")
        H.wait("!!document.getElementById('set-show-closed')", what="board section")
        H.shot("settings-board-1440-light")
        self.assertTrue(H.visible('[data-density-choice="compact"]'))
        self.assertTrue(H.visible('[data-density-choice="comfortable"]'))
        self.assertIn("Card density", H.text("#set-density-label"))


# ---------------------------------------------------------------- models

class TestBoardModelForm(Base):
    path = "/settings/models"

    def test_add_model_with_write_only_key(self):
        secret = "sk-qa-new-secret-0123456789Lmno"
        H.wait("!!document.getElementById('model-add')", what="Add a model")
        H.click("#model-add")
        H.wait("!!document.querySelector('.model-form') && "
               "!document.querySelector('.model-form').hidden", what="form")
        # Provider picker shows only what that provider needs.
        H.click('input[name="mf-provider"][value="command"]')
        self.assertTrue(H.visible("#mf-command"))
        self.assertFalse(H.visible("#mf-base_url"))
        self.assertFalse(H.visible("#mf-key"))
        H.click('input[name="mf-provider"][value="openai"]')
        self.assertTrue(H.visible("#mf-base_url"))
        self.assertTrue(H.visible("#mf-key"))
        self.assertEqual(H.attr("#mf-key", "type"), "password")
        self.assertEqual(H.attr("#mf-key", "autocomplete"), "off")
        where = H.text(".mf-keybox .settings-help")
        self.assertIn("private file", where.lower() + " ")
        set_value("#mf-name", "qa-new")
        set_value("#mf-model_id", "gpt-qa-2")
        set_value("#mf-key", secret)
        H.click(".mf-actions .primary")
        wait_text(".model-result", "Added qa-new")
        row = q("SELECT * FROM models WHERE name = 'qa-new'")
        self.assertTrue(row)
        self.assertEqual(row[0]["has_key"], 1)
        self.assertEqual(row[0]["key_hint"], "Lmno")
        wait_text('.model-row[data-model="qa-new"]', "ends in Lmno")
        # Write-only: never in the page, its storage, the URL or the API.
        leak = H.js("(() => { const s = %s; const all = document.documentElement.outerHTML"
                    " + JSON.stringify(localStorage) + JSON.stringify(sessionStorage)"
                    " + location.href + [...document.querySelectorAll('input,textarea')]"
                    ".map(i => i.value).join(' '); return all.includes(s); })()"
                    % json.dumps(secret))
        self.assertFalse(leak, "the key is readable in the page")
        status, body = H.api("GET", "/api/models")
        self.assertEqual(status, 200)
        self.assertNotIn(secret, json.dumps(body))
        for f in (H.db_file, pathlib.Path(str(H.db_file) + "-wal")):
            if f.exists():
                self.assertNotIn(secret.encode(), f.read_bytes(), f)
        H.shot("models-added-1440-light")
        self.assertNoErrors()

    def test_duplicate_name_inline_error(self):
        H.wait("!!document.getElementById('model-add')", what="Add a model")
        H.click("#model-add")
        set_value("#mf-name", "gpt-qa")
        set_value("#mf-model_id", "x")
        H.click(".mf-actions .primary")
        H.wait("!document.getElementById('mf-name-err').hidden", what="name error")
        self.assertIn("already exists", H.text("#mf-name-err"))
        self.assertEqual(H.attr("#mf-name", "aria-invalid"), "true")

    def test_remove_in_use_is_refused_with_reason(self):
        H.wait('!!document.querySelector(\'[data-k="use:local-llama"]\')',
               what="Use for workers")
        H.click('[data-k="use:local-llama"]')
        H.wait("(() => { const r = document.querySelector('.model-row[data-model=\"local-llama\"]');"
               " return r && r.innerText.includes('Workers use this'); })()", what="badge")
        self.assertEqual(q("SELECT worker_model FROM projects WHERE name = ?",
                           qa.PROJECT)[0]["worker_model"], "local-llama")
        H.click('[data-k="remove:local-llama"]')
        H.click('[data-k="yes:local-llama"]')
        H.wait("!!document.querySelector('.model-row[data-model=\"local-llama\"] .field-error')",
               what="refusal")
        msg = H.text('.model-row[data-model="local-llama"] .field-error')
        self.assertTrue(msg and "demo" in msg, msg)
        self.assertTrue(q("SELECT 1 FROM models WHERE name = 'local-llama'"))
        H.shot("models-remove-refused-1440-light")
        H.api("POST", "/api/projects/" + qa.PROJECT, {"worker_model": "opus"})

    def test_escape_closes_form_and_focus_returns(self):
        H.wait("!!document.getElementById('model-add')", what="Add a model")
        H.click("#model-add")
        H.wait("!document.querySelector('.model-form').hidden", what="form")
        H.key("Escape")
        H.wait("document.querySelector('.model-form').hidden", what="closed")
        self.assertEqual(H.js("document.activeElement.id"), "model-add")


# ---------------------------------------------------------------- triage

class TestTriagePage(Base):
    path = "/triage"

    def pick_first(self):
        H.wait("!!document.querySelector('.triage-pick')", what="triage rows")
        H.click(".triage-pick")
        H.wait("document.activeElement.classList.contains('triage-pick')",
               what="row focused")

    def test_header_count_and_keys_accept(self):
        n_new = len(q("SELECT 1 FROM triage WHERE status = 'new'"))
        self.assertIn(str(n_new), H.text("#triage-open") or H.attr("#triage-open", "aria-label"))
        self.pick_first()
        title = H.js("document.activeElement.querySelector('.triage-title').textContent")
        H.key("1")
        H.wait("!!document.querySelector('form.triage-form')", what="accept form")
        self.assertEqual(H.js("document.querySelector('form.triage-form input[name=title]').value"),
                         title)
        H.shot("triage-accept-form-1440-light")
        H.key("Enter", "ctrl")
        H.wait("!document.querySelector('form.triage-form')", what="accepted")
        row = q("SELECT status, task_id FROM triage WHERE title = ?", title)[0]
        self.assertEqual(row["status"], "accepted")
        self.assertTrue(row["task_id"])
        self.assertEqual(task_row(row["task_id"].split("--", 1)[1])["status"], "backlog")
        H.wait("(() => { const t = document.getElementById('triage-open');"
               " return (t.innerText + (t.getAttribute('aria-label') || '')).includes(%s); })()"
               % json.dumps(str(n_new - 1)), what="header count drops")
        self.assertNoErrors()

    def test_decline_needs_reason_then_h_snoozes(self):
        self.pick_first()
        title = H.js("document.activeElement.querySelector('.triage-title').textContent")
        H.key("2")
        H.wait("!!document.querySelector('form.triage-form')", what="decline form")
        H.key("Enter", "ctrl")
        H.wait("!document.querySelector('.triage-error').hidden", what="reason error")
        self.assertEqual(q("SELECT status FROM triage WHERE title = ?", title)[0]["status"], "new")
        H.key("Escape")
        H.wait("!document.querySelector('form.triage-form')", what="form closed")
        H.focus('.triage-pick[tabindex="0"]')
        title = H.js("document.activeElement.querySelector('.triage-title').textContent")
        H.key("h")
        H.wait("!!document.querySelector('form.triage-form .triage-snooze button')", what="snooze")
        H.click("form.triage-form .triage-snooze button")
        H.wait("!document.querySelector('form.triage-form')", what="snoozed")
        self.assertEqual(q("SELECT status FROM triage WHERE title = ?", title)[0]["status"],
                         "snoozed")


# ---------------------------------------------------------------- comments

class TestTaskComments(Base):

    def test_thread_in_time_order_with_verdict_and_add(self):
        H.open_task("qa-comments")
        H.wait("document.querySelectorAll('#detail-thread .th-comment').length >= 3",
               what="thread")
        text = H.text("#detail-thread")
        order = [text.find(s) for s in ("keep the thread in time order",
                                        "Looks good: tests pass",
                                        "done with the first pass",
                                        "reviewing now")]
        self.assertTrue(all(i >= 0 for i in order), order)
        self.assertEqual(order, sorted(order), "thread not in time order")
        self.assertTrue(H.exists("#detail-thread .th-event"), "no status changes in the thread")
        self.assertTrue(H.exists("#detail-thread .th-verdict"), "no review verdict in the thread")
        H.focus("#comment-new")
        H.type("QA comment from the board")
        H.key("Enter", "ctrl")
        wait_text("#detail-thread", "QA comment from the board")
        rows = q("SELECT author FROM comments WHERE body = 'QA comment from the board'")
        self.assertEqual([r["author"] for r in rows], ["you"])
        self.assertEqual(H.js("document.getElementById('comment-new').value"), "")
        H.shot("comments-1440-light")
        self.assertNoErrors()

    def test_only_own_comments_editable(self):
        H.open_task("qa-comments")
        H.wait("document.querySelectorAll('#detail-thread .th-comment').length >= 3",
               what="thread")
        per = H.js("[...document.querySelectorAll('#detail-thread .th-comment')].map(li =>"
                   " [li.innerText.slice(0, 80), !!li.querySelector('.th-actions')])")
        mine = [p for p in per if "keep the thread in time order" in p[0]]
        theirs = [p for p in per if "done with the first pass" in p[0]]
        self.assertTrue(mine and mine[0][1], per)
        self.assertTrue(theirs and not theirs[0][1], per)

    def test_comment_text_is_not_html(self):
        H.open_task("qa-comments")
        H.focus("#comment-new")
        H.type("<img src=x onerror=\"window.__xss=1\"> plain")
        H.key("Enter", "ctrl")
        wait_text("#detail-thread", "plain")
        time.sleep(0.3)
        self.assertFalse(H.js("!!window.__xss"))
        self.assertFalse(H.exists("#detail-thread img[src=x]"))


# ---------------------------------------------------------------- git links

class TestTaskGitLinks(Base):

    def test_chips_and_code_section(self):
        H.wait("(() => { const c = document.querySelector(%s);"
               " return c && /2 commits/.test(c.innerText); })()"
               % json.dumps(H.card_sel("qa-git-branch")), what="commits chip")
        short = H.facts["merge_sha"][:7]
        H.open_task("qa-git-branch")
        H.wait("!!document.querySelector('#detail-code .code-commits')", what="code section")
        code = H.text("#detail-code")
        self.assertIn("pm/qa-git-branch", code)
        self.assertIn("2 commits ahead of main", code)
        self.assertIn("Add feature part 2", code)
        self.assertEqual(H.js("document.querySelectorAll('#detail-code .code-commits li').length"), 2)
        cmd = H.text("#detail-code-cmd")
        self.assertTrue(cmd.startswith("git "), cmd)
        H.shot("git-code-1440-light")
        H.close_dialogs()
        H.open_task("qa-git-merged")
        H.wait("!!document.querySelector('#detail-code .code-sum')", what="merged section")
        self.assertIn("merged into", H.text("#detail-code"))
        self.assertIn(short, H.text("#detail-code"))
        self.assertNoErrors()

    def test_missing_branch_and_bad_ref(self):
        H.open_task("qa-transcript-live")  # its branch was never created
        H.wait("!!document.querySelector('#detail-code .code-line')", what="code")
        self.assertIn("doesn't exist yet", H.text("#detail-code"))
        conn = H.conn()
        try:
            from pmtool import db
            db.add_task(conn, qa.PROJECT, "qa-git-evil", "Evil branch name")
            db.update_task(conn, qa.PROJECT, "qa-git-evil", branch="--output=/tmp/qa-pwn")
        finally:
            conn.close()
        status, body = H.api("GET", "/api/x/gitlinks/%s/qa-git-evil" % qa.PROJECT)
        self.assertIn(status, (200, 400, 404))
        self.assertFalse(os.path.exists("/tmp/qa-pwn"))
        if status == 200:
            self.assertFalse(body.get("commits"))


# ---------------------------------------------------------------- transcripts

class TestAgentTranscripts(Base):

    def open_live(self):
        sel = H.card_sel("qa-transcript-live") + " .tx-chip"
        H.wait("!!document.querySelector(%s)" % json.dumps(sel), what="Transcript chip")
        H.show_card("qa-transcript-live")
        H.click(sel)
        H.wait("document.getElementById('transcript') && document.getElementById('transcript').open"
               " && document.querySelectorAll('#transcript .tx-row').length > 0", what="viewer")

    def test_live_tail_grows_and_masks(self):
        # Enough lines that the viewer scrolls.
        qa.grow_transcript(H.facts["tx"]["live"], n=40, start=500)
        self.open_live()
        n0 = H.js("document.querySelectorAll('#transcript .tx-row').length")
        self.assertIn("Live", H.text("#transcript .tx-state"))
        qa.grow_transcript(H.facts["tx"]["live"], n=2, start=200)
        wait_text("#transcript .tx-list", "Live line 201", timeout=15)
        self.assertGreater(H.js("document.querySelectorAll('#transcript .tx-row').length"), n0)
        # Following the end; scrolled up: no auto-scroll, a Jump to latest
        # button instead.
        self.assertTrue(H.js("(() => { const s = document.querySelector('#transcript .tx-scroll');"
                             " return s.scrollHeight > s.clientHeight + 50 &&"
                             " s.scrollHeight - s.scrollTop - s.clientHeight < 48; })()"),
                        "viewer does not follow the end")
        x, y = H.center("#transcript .tx-scroll")
        for _ in range(6):
            H.cdp.call("Input.dispatchMouseEvent", type="mouseWheel", x=x, y=y,
                       deltaX=0, deltaY=-800)
        time.sleep(0.5)
        qa.grow_transcript(H.facts["tx"]["live"], n=1, start=300)
        H.wait("!document.querySelector('#transcript .tx-jump').hidden", timeout=15,
               what="Jump to latest")
        H.shot("transcript-live-1440-light")
        H.click("#transcript .tx-jump")
        H.wait("document.querySelector('#transcript .tx-jump').hidden", what="jumped")
        # Expand every tool row, then no secret may be on the page.
        H.js("document.querySelectorAll('#transcript .tx-row button[aria-expanded=false]')"
             ".forEach(b => b.click())")
        time.sleep(0.4)
        self.assertGreater(H.js("document.querySelectorAll('#transcript .tx-toggle"
                                "[aria-expanded=true]').length"), 0, "no tool row expanded")
        page = H.js("document.getElementById('transcript').innerText")
        for name, secret in qa.SECRETS.items():
            core = secret.split()[-1].split("=")[-1]
            self.assertNotIn(core, page, name)
        self.assertNotIn(qa.MODEL_KEY, page)
        H.key("Escape")
        H.wait("!document.getElementById('transcript').open", what="viewer closed")
        self.assertNoErrors()

    def test_api_masks_secrets_and_paginates(self):
        status, d = H.api("GET", "/api/transcript/%s/qa-transcript-live?limit=2" % qa.PROJECT)
        self.assertEqual(status, 200)
        self.assertEqual(len(d["items"]), 2)
        self.assertTrue(d.get("more") and d.get("next"))
        status, d = H.api("GET", "/api/transcript/%s/qa-transcript-live?limit=500" % qa.PROJECT)
        blob = json.dumps(d)
        for name, secret in qa.SECRETS.items():
            core = secret.split()[-1].split("=")[-1]
            self.assertNotIn(core, blob, name)
        self.assertNotIn(qa.MODEL_KEY, blob)

    def test_path_safety(self):
        readme = (qa.ROOT / "README.md").read_text()[:60]
        with open("/etc/hosts") as f:
            hosts = [ln.strip() for ln in f if ln.strip() and not ln.startswith("#")]
        for slug in ("qa-transcript-outside", "qa-transcript-symlink", "qa-transcript-etc"):
            status, d = H.api("GET", "/api/transcript/%s/%s" % (qa.PROJECT, slug))
            blob = json.dumps(d)
            self.assertNotIn(readme[:40], blob, slug)
            for ln in hosts[:3]:
                self.assertNotIn(json.dumps(ln)[1:-1], blob, slug)
            if status == 200:
                self.assertFalse(d.get("items"), slug)
        for path in ("/api/transcript/%s/..%%2f..%%2fetc%%2fpasswd" % qa.PROJECT,
                     "/api/transcript/%s/qa-transcript-live?run=../../etc/passwd" % qa.PROJECT):
            status, d = H.api("GET", path)
            self.assertNotIn("root:", json.dumps(d))

    def test_missing_file_and_archived_copy(self):
        status, d = H.api("GET", "/api/transcript/%s/qa-transcript-gone" % qa.PROJECT)
        self.assertEqual(d.get("state"), "missing", d)
        status, d = H.api("GET", "/api/transcript/%s/qa-transcript-kept" % qa.PROJECT)
        self.assertEqual(d.get("state"), "archived", d)
        self.assertTrue(d.get("items"))
        H.open_task("qa-transcript-gone")
        H.wait("!!document.querySelector('#detail-transcript-wrap:not([hidden]) .tx-msg')",
               what="missing line")
        self.assertTrue(H.text("#detail-transcript-wrap .tx-msg"))
        H.shot("transcript-missing-1440-light")


# ---------------------------------------------------------------- templates

class TestTaskTemplates(Base):

    def open_create(self):
        H.wait("!!document.querySelector('.lane-add')", what="lane add")
        H.js("document.querySelector('.lane-add').click()")
        H.wait("document.getElementById('create').open", what="create dialog")
        H.wait("document.getElementById('create-template') &&"
               " document.getElementById('create-template').options.length > 1", what="templates")

    def choose(self, name):
        H.js("(() => { const s = document.getElementById('create-template'); s.value = %s;"
             " s.dispatchEvent(new Event('change', {bubbles: true})); })()" % json.dumps(name))

    def test_picker_fills_and_creates(self):
        self.open_create()
        names = H.js("[...document.getElementById('create-template').options].map(o => o.value)")
        for n in ("bug", "feature", "board-feature", "spike", "follow-up"):
            self.assertIn(n, names)
        self.choose("spike")
        H.wait("document.getElementById('create-detail').value.includes('[[')", what="skeleton")
        self.assertIn("## Done when", H.js("document.getElementById('create-detail').value"))
        self.assertEqual(H.js("document.getElementById('create-priority').value"), "P2")
        # The first [[blank]] is selected, so typing replaces it.
        self.assertTrue(H.js("(() => { const t = document.getElementById('create-detail');"
                             " return document.activeElement === t && t.value.slice("
                             "t.selectionStart, t.selectionEnd).startsWith('[['); })()"))
        H.type("Can the board show attachments?")
        self.assertIn("help", H.attr("#create-template", "aria-describedby"))
        self.assertIn("Spike:", H.text("#create-template-help"))
        H.shot("templates-create-1440-light")
        set_value("#create-title", "Attachments storage")
        H.click("#create-save")
        H.wait("!document.getElementById('create').open", what="created")
        rows = q("SELECT title, labels, detail, priority FROM tasks WHERE title LIKE '%Attachments storage'")
        self.assertTrue(rows)
        self.assertEqual(rows[0]["title"], "Spike: Attachments storage")
        self.assertIn("spike", rows[0]["labels"])
        self.assertIn("Can the board show attachments?", rows[0]["detail"])
        self.assertNoErrors()

    def test_existing_detail_asks_first(self):
        self.open_create()
        H.focus("#create-detail")
        H.type("My own notes")
        self.choose("spike")
        H.wait("!document.querySelector('#create .template-ask').hidden", what="ask")
        H.click("#create .template-ask button:nth-child(2)")
        self.assertEqual(H.js("document.getElementById('create-detail').value"), "My own notes")
        self.assertEqual(H.js("document.getElementById('create-template').value"), "")
        H.js("document.getElementById('create-detail').value = ''")


# ---------------------------------------------------------------- sprint updates

class TestSprintUpdates(Base):

    def test_strip_popover_and_post(self):
        H.wait("!!document.getElementById('sprint-update-open')", what="update line")
        line = H.text("#sprint-update-open")
        self.assertIn("Transcripts need another pass", line)
        self.assertIn("At risk", line)
        H.click("#sprint-update-open")
        H.wait("!document.getElementById('su-pop').hidden", what="popover")
        self.assertEqual(H.attr("#sprint-update-open", "aria-expanded"), "true")
        self.assertEqual(H.js("document.querySelectorAll('#su-pop .su-item').length"), 2)
        H.click('#su-pop input[name="su-health"][value="off-track"]')
        H.focus("#su-text")
        H.type("QA: blocked on the model form.")
        H.key("Enter", "ctrl")
        wait_text("#sprint-update-open", "QA: blocked on the model form.")
        rows = q("SELECT health, author FROM sprint_updates WHERE body LIKE 'QA: blocked%'")
        self.assertEqual(rows, [{"health": "off-track", "author": "you"}])
        H.shot("sprint-update-pop-1440-light")
        self.assertNoErrors()

    def test_escape_closes_popover_focus_back(self):
        H.click("#sprint-update-open")
        H.wait("!document.getElementById('su-pop').hidden", what="popover")
        H.key("Escape")
        H.wait("document.getElementById('su-pop').hidden", what="closed")
        self.assertEqual(H.js("document.activeElement.id"), "sprint-update-open")


# ---------------------------------------------------------------- archive

class TestTaskAutoArchive(Base):

    def test_done_lane_hides_archived_with_show(self):
        H.wait("!!document.getElementById('archive-note')", what="archive note")
        note = H.text("#archive-note")
        self.assertRegex(note, r"\d+ archived")
        self.assertFalse(H.exists(H.card_sel("qa-archived-old")))
        self.assertTrue(H.exists(H.card_sel("qa-done-recent")))
        H.shot("archive-note-1440-light")
        H.click("#archive-show")
        H.wait("!!document.querySelector(%s)" % json.dumps(H.card_sel("qa-archived-old")),
               what="archived shown")
        H.click("#archive-show")
        H.wait("!document.querySelector(%s)" % json.dumps(H.card_sel("qa-archived-old")),
               what="hidden again")

    def test_search_include_archived_and_direct_link(self):
        H.focus("#filter-q")
        H.type("Old done task")
        H.wait("!!document.getElementById('archive-search-wrap') &&"
               " !document.getElementById('archive-search-wrap').hidden", what="include archived")
        self.assertFalse(H.exists(H.card_sel("qa-archived-old")))
        H.click("#archive-search")
        H.wait("!!document.querySelector(%s)" % json.dumps(H.card_sel("qa-archived-old")),
               what="found by search")
        H.js("document.getElementById('archive-search').checked &&"
             " document.getElementById('archive-search').click()")
        H.js("(() => { const s = document.getElementById('filter-q'); s.value = '';"
             " s.dispatchEvent(new Event('input', {bubbles: true})); })()")
        # The board has no task URLs: links to a task go through the command
        # menu and the sheet's links, which still find archived tasks.
        H.goto("/", "1440", "light")
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="command menu")
        H.type("Old done task")
        H.wait("[...document.querySelectorAll('#cmdk .cmdk-item')].some(o =>"
               " o.innerText.includes('Old done task'))", what="archived task listed")
        H.key("Enter")
        H.wait("document.getElementById('detail').open", what="detail of archived task")
        H.wait("!!document.getElementById('detail-archived') &&"
               " !document.getElementById('detail-archived').hidden", what="archived badge")
        H.shot("archive-detail-1440-light")


# ---------------------------------------------------------------- auto-refresh

class TestBoardAutoRefresh(Base):
    # Sprint 10 QA split this test in two (one probe run): the idle reload
    # broke with the Sprint combobox (qa-bug-auto-refresh-idle-blocked-by-
    # sprint-combo); the banner and the Reload button still work. Both
    # bugs fixed on 973c47a (qa-fixes-s10-a).
    facts = None

    def probe(self):
        if TestBoardAutoRefresh.facts is None:
            TestBoardAutoRefresh.facts = qa.probe_auto_refresh(H)
        return TestBoardAutoRefresh.facts

    def test_static_change_banner_reload_and_button(self):
        f = self.probe()
        self.assertTrue(f["api_build_after_edit"]["stale"])
        self.assertIn("pm serve --ensure", f["stale_banner"] or "")
        self.assertFalse(f["reloaded_on_edit_only"])
        self.assertNotEqual(f["build_before"], f["build_after_restart"])
        self.assertIn("Reload", f["reload_button"] or "")
        self.assertFalse(f["reloaded_while_busy"], "reloaded with a dialog open")

    # Sprint 10 QA: the Reload button sat under the modal sheet (inert);
    # the click closed the sheet. Sprint 9 passed only because the idle
    # reload then ran. Was expectedFailure for
    # qa-bug-reload-button-inert-under-sheet; fixed in qa-fixes-s10-a
    # (merged 973c47a), re-tested by qa-s10-report.
    def test_reload_button_works_with_sheet_open(self):
        f = self.probe()
        self.assertTrue(f["sheet_open_at_click"])
        self.assertTrue(f.get("button_hit"), "the Reload button is under the modal sheet")
        self.assertTrue(f.get("button_reloads"))

    # Was expectedFailure for qa-bug-auto-refresh-idle-blocked-by-sprint-
    # combo; fixed in qa-fixes-s10-a (merged 973c47a), re-tested by
    # qa-s10-report.
    def test_idle_reload_keeps_url(self):
        f = self.probe()
        self.assertTrue(f["idle_reload"], "page did not reload itself when idle")
        self.assertTrue(f["url_kept"])
        self.assertFalse(f["banner_after_reload"])


# ---------------------------------------------------------------- plugins

class TestPluginsBoard(Base):

    def test_route_module_command_and_cli(self):
        self.assertIn("qa-probe", H.mounted)
        status, d = H.api("GET", "/api/x/qa-probe/ping?project=demo")
        self.assertEqual((status, d), (200, {"pong": True, "project": "demo"}))
        H.wait("window.__qaProbeMounted === 1", what="module mounted")
        H.wait("(() => { const c = document.querySelector(%s); return c && c.innerText.includes('probe'); })()"
               % json.dumps(H.card_sel("qa-comments")), what="card chip")
        H.open_task("qa-comments")
        H.wait("!!document.querySelector('.plugin-detail[data-plugin=qa-probe]:not([hidden]) .qa-probe-detail')",
               what="detail section")
        self.assertIn("qa-comments", H.text(".qa-probe-detail"))
        H.close_dialogs()
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="command menu")
        H.type("QA probe")
        H.wait("[...document.querySelectorAll('#cmdk .cmdk-item')].some(o => o.innerText.includes('QA probe: ping'))",
               what="plugin command")
        H.key("Enter")
        H.wait("document.documentElement.dataset.qaProbe === 'pong'", what="command ran")
        rc, out, err = qa.run_plugin_command(H)
        self.assertEqual(rc, 0, err)
        self.assertEqual(json.loads(out), {"probe": "ok", "project": "demo"})
        self.assertNoErrors()

    def test_settings_list_toggle_unmounts(self):
        H.goto("/settings/plugins", "1440", "light")
        H.wait("!!document.getElementById('plugin-on-qa-probe')", what="plugin row")
        self.assertTrue(H.js("document.getElementById('plugin-on-qa-probe').checked"))
        wait_text(".plugin-settings", "Probe settings section")
        H.click("#plugin-on-qa-probe")
        H.wait("!document.getElementById('plugin-on-qa-probe').checked", what="off")
        H.wait("!document.querySelector('.qa-probe-settings')", what="section removed")
        H.goto("/", "1440", "light")
        time.sleep(1.0)
        self.assertFalse(H.js("(() => { const c = document.querySelector(%s);"
                              " return !!c && c.innerText.includes('probe'); })()"
                              % json.dumps(H.card_sel("qa-comments"))))
        status, _ = H.api("GET", "/api/x/qa-probe/ping")
        self.assertNotEqual(status, 200)
        H.goto("/settings/plugins", "1440", "light")
        H.wait("!!document.getElementById('plugin-on-qa-probe')", what="plugin row")
        H.click("#plugin-on-qa-probe")
        H.wait("document.getElementById('plugin-on-qa-probe').checked", what="on again")

    def test_served_files_path_safety(self):
        status, _ = H.api("GET", "/x/qa-probe/probe.js")
        self.assertEqual(status, 200)
        for path in ("/x/qa-probe/../pm-plugin.json", "/x/qa-probe/%2e%2e/plugin.py",
                     "/x/qa-probe/..%2fplugin.py", "/x/qa-probe/%2e%2e%2f%2e%2e%2fpm.db"):
            status, body = H.api("GET", path)
            self.assertNotEqual(status, 200, path)
            self.assertNotIn("def setup", str(body), path)


# ---------------------------------------------------------------- squads

class TestSquadPages(Base):
    path = "/squads"

    def test_squads_rows_and_open_board(self):
        H.wait("document.querySelectorAll('.squad-card .sq-name').length >= 2",
               what="squad rows")
        self.assertIn("web", H.texts(".squad-card .sq-name"))
        # The demo's two squad leads have not started and both use the
        # built-in build type, so neither lead needs attention.
        self.assertEqual(H.text("#squads-summary"), "Nothing needs you. 2 squads: 2 not started.")
        H.click('.squad-card a[href*="/squad/web"]')
        H.wait("location.pathname === '/squad/web'", what="squad board")
        H.wait_rendered()
        ids = H.js("[...document.querySelectorAll('#board article.card')].map(c => c.dataset.id)")
        self.assertTrue(ids)
        squads = {r["squad"] for i in ids for r in q("SELECT squad FROM tasks WHERE id = ?", i)}
        self.assertEqual(squads, {"web"})
        self.assertNoErrors()

    def sprint_name_shown(self, path):
        H.goto(path, "390", "light")
        H.wait("!!document.getElementById('sprint-name') &&"
               " document.getElementById('sprint-name').textContent.length > 0", what="strip")
        r = H.js("(() => { const e = document.getElementById('sprint-name');"
                 " return [e.clientWidth, e.scrollWidth, e.textContent]; })()")
        H.shot("strip-%s-390-light" % path.strip("/").replace("/", "-") or "board")
        return r

    def test_board_strip_sprint_name_readable_390(self):
        w, sw, text = self.sprint_name_shown("/")
        self.assertGreaterEqual(w / float(sw), 0.5, (w, sw, text))

    # Was expectedFailure for qa-bug-squad-strip-sprint-name-390; fixed in
    # qa-fixes-s9-b (53ef29c), re-tested by Sprint 10 QA.
    def test_squad_strip_sprint_name_readable_390(self):
        w, sw, text = self.sprint_name_shown("/squad/web")
        self.assertGreaterEqual(w / float(sw), 0.5, (w, sw, text))

    def test_unknown_squad_page(self):
        H.goto("/squad/nope", "1440", "light")
        time.sleep(0.5)
        self.assertEqual(H.js("document.querySelectorAll('#board article.card').length"), 0)
        self.assertTrue(H.js("document.body.innerText.includes('nope')"))
        self.assertEqual([e for e in H.errors() if e[0] == "exception"], [])


# ---------------------------------------------------------------- matrix

class TestPageMatrix(unittest.TestCase):
    """Every page at 390/1024/1440 in light and dark: no sideways scroll,
    off-screen or clipped text, overlaps, header wrap, or page errors."""

    def run_page(self, name):
        path = dict(qa.PAGES)[name]
        H.close_dialogs()
        for row in qa.probe_matrix(H, pages=[(name, path)]):
            with self.subTest(width=row["width"], theme=row["theme"]):
                self.assertEqual(qa.layout_problems(row["layout"], row["width"]), [])
                self.assertEqual([e for e in row["errors"] if "favicon" not in e[1]], [])

    def test_board(self):
        self.run_page("board")

    def test_settings(self):
        self.run_page("settings")

    def test_models(self):
        self.run_page("models")

    def test_plugins(self):
        self.run_page("plugins")

    def test_triage(self):
        self.run_page("triage")

    def test_squads(self):
        self.run_page("squads")

    def test_squad_web(self):
        self.run_page("squad-web")


# ---------------------------------------------------------------- states

class TestFeatureStates(Base):
    """The sheets, viewers, popovers and forms the sprint added, opened at
    390 (taps) and 1024 px in dark: no layout breakage, no page errors."""

    def check(self, name):
        probs = qa.layout_problems(H.layout(), H.width)
        H.shot("state-%s-%s-%s" % (name, H.width, H.theme))
        self.assertEqual(probs, [], name)

    def each_view(self, fn):
        for width in ("390", "1024"):
            with self.subTest(width=width):
                H.close_dialogs()
                H.goto("/", width, "dark")
                fn(width)
                H.close_dialogs()

    def test_detail_sheet_thread_and_code(self):
        def run(width):
            H.open_task("qa-comments")
            H.wait("document.querySelectorAll('#detail-thread .th-comment').length >= 3",
                   what="thread")
            H.js("document.getElementById('detail-thread').scrollIntoView()")
            self.check("detail-thread")
            H.close_dialogs()
            H.open_task("qa-git-branch")
            H.wait("!!document.querySelector('#detail-code .code-commits')", what="code")
            H.js("document.getElementById('detail-code').scrollIntoView()")
            self.check("detail-code")
        self.each_view(run)

    def test_transcript_viewer(self):
        def run(width):
            sel = H.card_sel("qa-transcript-live") + " .tx-chip"
            H.show_card("qa-transcript-live")
            H.wait("!!document.querySelector(%s)" % json.dumps(sel), what="chip")
            H.click(sel)
            H.wait("document.getElementById('transcript').open &&"
                   " document.querySelectorAll('#transcript .tx-row').length > 0", what="viewer")
            self.check("transcript")
        self.each_view(run)

    def test_sprint_update_popover(self):
        def run(width):
            if not H.visible("#sprint-update-open"):
                H.click("#sprint-strip .sprint-head, #sprint-strip button[aria-expanded]")
            H.click("#sprint-update-open")
            H.wait("!document.getElementById('su-pop').hidden", what="popover")
            self.check("sprint-update")
        self.each_view(run)

    def test_triage_accept_form(self):
        def run(width):
            H.goto("/triage", width, "dark")
            H.wait("!!document.querySelector('.triage-pick')", what="rows")
            H.click(".triage-pick")
            H.click('#triage-pane [data-action="accept"]')
            H.wait("!!document.querySelector('form.triage-form')", what="accept form")
            self.check("triage-accept")
            H.key("Escape")
        self.each_view(run)

    def test_model_form(self):
        def run(width):
            H.goto("/settings/models", width, "dark")
            H.wait("!!document.getElementById('model-add')", what="Add")
            H.click("#model-add")
            H.wait("!document.querySelector('.model-form').hidden", what="form")
            self.check("model-form")
            H.key("Escape")
        self.each_view(run)

    def test_create_with_template(self):
        def run(width):
            H.js("document.querySelector('.lane-add').click()")
            H.wait("document.getElementById('create').open &&"
                   " document.getElementById('create-template').options.length > 1", what="create")
            H.js("(() => { const s = document.getElementById('create-template'); s.value = 'bug';"
                 " s.dispatchEvent(new Event('change', {bubbles: true})); })()")
            time.sleep(0.3)
            self.check("create-template")
            H.js("document.getElementById('create-detail').value = ''")
        self.each_view(run)


# ---------------------------------------------------------------- a11y

class TestAccessibility(Base):

    def tab_check(self, path, width="1440"):
        H.goto(path, width, "light")
        seq = qa.tab_walk(H, 25)
        # Sprint 11 QA (qa-s11-board-pages): board-closed-leftovers took the
        # Sprint picker and Show closed off /squads, so its walk now has
        # fewer than 25 stops and runs past the last control. There focus
        # leaves the page for the browser's own UI (<body> in headless
        # Chrome) and the next Tab comes back to the first stop: that is
        # the wrap (as test_board_pages_s10's walk allows), not focus lost.
        if seq and seq[-1]["desc"] == "body":
            H.key("Tab")
            seq.append(H.focused())
        for i, f in enumerate(seq):
            if f["desc"] == "body" and 0 < i < len(seq) - 1:
                back = seq[i + 1]
                self.assertNotEqual(back["desc"], "body", "Tab does not come back to the page")
                self.assertIn(back["desc"], [s["desc"] for s in seq[:3]] + ["a#skip-board.skip-link"],
                              "after the wrap: %s" % back)
                seq = seq[:i]
                break
        lost = [i for i, f in enumerate(seq) if f["desc"] == "body"]
        self.assertEqual(lost, [], "focus fell to <body> at Tab %s" % lost)
        unnamed = [f["desc"] for f in seq if not f.get("name")]
        self.assertEqual(unnamed, [], "focused without a name")
        no_ring = [f["desc"] for f in seq if not f.get("ring")]
        self.assertEqual(no_ring, [], "focused without a visible ring")
        return seq

    def test_tab_order_board(self):
        seq = self.tab_check("/")
        first = [f["desc"] for f in seq[:3]]
        self.assertTrue(any("skip" in d or "board" in d.lower() or "header" in d or "a" in d
                            for d in first), first)

    def test_tab_order_settings(self):
        self.tab_check("/settings")

    def test_tab_order_triage(self):
        self.tab_check("/triage")

    def test_tab_order_squads(self):
        self.tab_check("/squads")

    def test_escape_closes_dialogs(self):
        H.open_task("qa-comments")
        opener = H.card_sel("qa-comments") + " .card-title"
        H.key("Escape")
        H.wait("!document.getElementById('detail').open", what="detail closed")
        self.assertTrue(H.js("document.activeElement.matches(%s)" % json.dumps(opener)),
                        H.focused())
        H.key("k", "ctrl")
        H.wait("document.getElementById('cmdk').open", what="cmdk")
        H.key("Escape")
        H.wait("!document.getElementById('cmdk').open", what="cmdk closed")
        H.js("document.querySelector('.lane-add').click()")
        H.wait("document.getElementById('create').open", what="create")
        H.key("Escape")
        H.wait("!document.getElementById('create').open", what="create closed")

    def test_ax_names_and_roles(self):
        bad = {}
        for name, path in qa.PAGES:
            H.goto(path, "1440", "light")
            missing, roles = qa.ax_problems(H)
            if missing:
                bad[name] = missing
            self.assertIn("main", roles, name)
        H.goto("/", "1440", "light")
        H.open_task("qa-transcript-live")
        missing, roles = qa.ax_problems(H)
        if missing:
            bad["detail"] = missing
        self.assertIn("dialog", roles)
        self.assertEqual(bad, {})

    def test_contrast_both_themes(self):
        r = qa.contrast_check()
        self.assertEqual(r["rc"], 0, r["summary"])
        self.assertEqual(r["fails"], [])
        self.assertGreater(r["light"], 0)
        self.assertGreater(r["dark"], 0)


if __name__ == "__main__":
    unittest.main()
