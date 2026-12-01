"""Small board fixes (board-leftovers-3): the G keys' one rule (go-keys.js),
and the other leftovers listed in changes/board-leftovers-3.md. Static checks
always run; the Chrome checks need PM_BROWSER_TESTS=1 (and Chrome)."""
import importlib.util
import os
import pathlib
import shutil
import tempfile
import threading
import time
import unittest

from pmtool import db
from tests import board_files
from tests.test_cli import CLITestCase

ROOT = pathlib.Path(__file__).resolve().parent.parent
read = board_files.read


class TestGoKeysWiring(unittest.TestCase):
    def test_every_g_key_uses_the_shared_helper(self):
        for name, letter in (("inbox.js", "i"), ("triage.js", "t"), ("settings.js", "s")):
            js = read(name)
            self.assertIn('import { goKey } from "/go-keys.js";', js)
            self.assertIn('goKey("%s", ' % letter, js)
            self.assertNotIn("chordAt", js)
            self.assertNotIn("CHORD_MS", js)
        # No other module keeps its own G timer.
        for name in board_files.MODULES:
            if name != "go-keys.js":
                self.assertNotRegex(read(name), r'k === "g" && ', name)

    def test_rule_is_in_the_shortcuts_dialog(self):
        page = board_files.served("index.html")
        self.assertIn("<dt><kbd>G</kbd> then a letter</dt>", page)
        self.assertIn("<kbd>Esc</kbd> or waiting cancels", page)
        js = read("go-keys.js")
        self.assertIn("export var GO_MS = 1000;", js)
        self.assertIn('window.addEventListener("keydown", onKey, true);', js)
        self.assertIn("/css/400-go-keys.css", board_files.board_assets.stylesheets())


class TestParentKeyWiring(unittest.TestCase):
    def test_key_menu_item_and_shortcut(self):
        js = read("parent-key.js")
        self.assertIn('act: "parent", hint: "U",', js)
        self.assertIn('"Open parent: "', js)
        self.assertEqual(board_files.features()["parent-key"][:2], ("parent-key.js", 401))
        self.assertIn("<dt><kbd>U</kbd></dt><dd>Open the task it is part of (its parent)</dd>",
                      board_files.served("index.html"))


class TestStatusAllLeavesArchivedOut(CLITestCase):
    """pm status --all counts like pm status: archived done tasks left out."""

    def setUp(self):
        super().setUp()
        self.ok("-p", "demo", "project", "set", "--goal", "g")
        for slug in ("old", "new", "open"):
            self.ok("-p", "demo", "task", "add", slug, slug.title())
        self.ok("-p", "demo", "task", "move", "old", "done")
        self.ok("-p", "demo", "task", "move", "new", "done")
        conn = db.connect()
        self.addCleanup(conn.close)
        tid = db.task_id("demo", "old")
        with conn:
            conn.execute("UPDATE events SET ts = '2025-01-01T00:00:00Z' WHERE task_id = ? AND kind = 'status'", (tid,))
            conn.execute("UPDATE tasks SET updated = '2025-01-01T00:00:00Z' WHERE id = ?", (tid,))

    def test_counts(self):
        d = self.j("status", "--all")
        self.assertEqual(d["totals"]["done"], 1)
        (p,) = d["projects"]
        self.assertEqual((p["counts"]["done"], p["archived"]), (1, 1))
        self.assertEqual(d["archived"], 1)
        text = self.ok("status", "--all")
        self.assertIn("demo: 0 blocked, 0 review, 0 in progress, 1 backlog, 1 done;", text)
        self.assertIn("Archived: 1 done task left out (pm status --all --archived counts them)", text)
        d = self.j("status", "--all", "--archived")
        self.assertEqual(d["totals"]["done"], 2)
        self.assertNotIn("Archived:", self.ok("status", "--all", "--archived"))


class TestBoardEditIsOneTransaction(unittest.TestCase):
    """A board edit (single or batch) and its board_edit event commit
    together: when the event can't be written, the edit is rolled back."""

    def setUp(self):
        self.conn = db.connect(":memory:")
        self.addCleanup(self.conn.close)
        db.upsert_project(self.conn, "p")
        db.add_task(self.conn, "p", "a", "A")

    def test_event_and_edit_together(self):
        from pmtool.routes.tasks import apply_edit
        t = apply_edit(self.conn, "p", "a", {"priority": "P0", "status": "review"}, {"batch": "b1"})
        self.assertEqual((t["priority"], t["status"]), ("P0", "review"))
        (ev,) = db.list_events(self.conn, "p", task_id=t["id"], limit=1)
        self.assertEqual(ev["kind"], "board_edit")
        self.assertEqual(ev["data"]["fields"], {"priority": "P0", "status": "review"})
        self.assertEqual(ev["data"]["changes"]["status"], {"old": "backlog", "new": "review"})
        self.assertEqual((ev["data"]["source"], ev["data"]["batch"]), ("local-board", "b1"))
        # Nothing changed: no event.
        n = len(db.list_events(self.conn, "p", limit=100))
        apply_edit(self.conn, "p", "a", {"priority": "P0"})
        self.assertEqual(len(db.list_events(self.conn, "p", limit=100)), n)

    def test_a_failed_event_rolls_the_edit_back(self):
        from unittest import mock
        from pmtool.routes.tasks import apply_edit
        real = db._log

        def failing(conn, project, kind, *a, **k):
            if kind == "board_edit":
                raise RuntimeError("disk full")
            return real(conn, project, kind, *a, **k)

        with mock.patch.object(db, "_log", failing):
            with self.assertRaises(RuntimeError):
                apply_edit(self.conn, "p", "a", {"priority": "P0"})
        t = db.get_task(self.conn, "p", "a")
        self.assertNotEqual(t["priority"], "P0")
        self.assertEqual([e["kind"] for e in db.list_events(self.conn, "p", limit=100)
                          if e["kind"] in ("update", "board_edit")], [])


def load_shots():
    spec = importlib.util.spec_from_file_location("board_shots", ROOT / "scripts" / "board_shots.py")
    shots = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shots)
    return shots


KEYS = {"Escape": ("Escape", 27, ""), "Enter": ("Enter", 13, "\r"), "Tab": ("Tab", 9, "")}


class Browser:
    """One served demo DB and one headless Chrome page, for a test class."""

    def __init__(self, case_cls, n_tasks=30, prepare=None):
        self.shots = shots = load_shots()
        if not shots.find_chrome():
            raise unittest.SkipTest("Chrome not found")
        from pmtool import server
        self.tmp = tempfile.mkdtemp()
        case_cls.addClassCleanup(shutil.rmtree, self.tmp, True)
        path = shots.prepare_db(self.tmp, None, n_tasks)
        if prepare:
            from pmtool import db
            conn = db.connect(path)
            try:
                prepare(conn)
            finally:
                conn.close()
        self.db_path = path
        srv = server.BoardServer("127.0.0.1", 0, db_path=path)
        srv.quiet = True
        threading.Thread(target=srv.serve_forever, args=(0.05,), daemon=True).start()
        case_cls.addClassCleanup(srv.server_close)
        case_cls.addClassCleanup(srv.shutdown)
        self.url = srv.url
        prof = pathlib.Path(self.tmp) / "prof"
        prof.mkdir()
        chrome = shots.Chrome(shots.find_chrome(), prof)
        case_cls.addClassCleanup(chrome.close)
        chrome.wait_port()
        ws = shots.WebSocket(chrome.page_ws_url())
        case_cls.addClassCleanup(ws.close)
        self.cdp = shots.CDP(ws)
        self.cdp.call("Page.enable")
        # PM_THEME=<id>: every page in that theme (tests/theme_env.py).
        from tests import theme_env
        self.theme = theme_env.apply(self.cdp)

    def size(self, w, h):
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h, deviceScaleFactor=1, mobile=False)

    def open(self, path="/", rendered=True):
        # rendered=False: return once the page has loaded, for a test that
        # then waits on its own conditions (wait_rendered's settling, three
        # equal reads 0.15 s apart, is most of a 54-page sweep's time).
        # No Runtime.evaluate until the new page has loaded: one sent while
        # Chrome swaps the documents can go unanswered (the socket's 30 s
        # TimeoutError in TestGalleryFontSwapInChrome and
        # TestGalleryWordsInChrome under load). A fixed 0.2 s sleep used to
        # stand in for the load; on a loaded machine wait_rendered's checks
        # then ran mid-navigation. Wait for Page.navigate's reply, then for
        # the new document's Page.loadEventFired (Page.enable is on; events
        # come in order, so one after the reply is this navigation's).
        # That wait is on the load itself, so it gets its own deadline: at a
        # load average of 200 on a shared machine a page load took over the
        # socket's 30 s.
        import json
        import socket
        cdp = self.cdp
        cdp.next_id += 1
        mid = cdp.next_id
        cdp.ws.send_text(json.dumps({"id": mid, "method": "Page.navigate",
                                     "params": {"url": self.url.rstrip("/") + path}}))
        replied = False
        end = time.monotonic() + self.LOAD_S
        was = cdp.ws.sock.gettimeout()
        try:
            while True:
                left = end - time.monotonic()
                if left <= 0:
                    raise AssertionError("%s did not load within %d s" % (path, self.LOAD_S))
                cdp.ws.sock.settimeout(left)
                try:
                    msg = json.loads(cdp.ws.recv_text())
                except socket.timeout:
                    raise AssertionError("%s did not load within %d s" % (path, self.LOAD_S)) from None
                if msg.get("id") == mid:
                    err = msg.get("error") or msg.get("result", {}).get("errorText")
                    if err:
                        raise AssertionError("navigating to %s: %s" % (path, err))
                    replied = True
                    # No loaderId: a same-document navigation (only the
                    # #hash differs from the page's address), which fires
                    # no load event; it is done once Chrome replies.
                    if "loaderId" not in msg.get("result", {}):
                        break
                elif replied and msg.get("method") == "Page.loadEventFired":
                    break
        finally:
            cdp.ws.sock.settimeout(was)
        if rendered:
            self.shots.wait_rendered(cdp)

    LOAD_S = 90

    def js(self, expr):
        return self.cdp.evaluate(expr)

    def wait(self, expr, timeout=5.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            v = self.js(expr)
            if v:
                return v
            time.sleep(0.05)
        raise AssertionError("timed out waiting for: " + expr)

    def key(self, k, shift=False):
        if k in KEYS:
            name, vk, text = KEYS[k]
            code = name
        else:
            name, vk, text, code = k, ord(k.upper()), k, "Key" + k.upper()
        mods = 8 if shift else 0
        self.cdp.call("Input.dispatchKeyEvent", type="keyDown", key=name, code=code, text=text,
                      windowsVirtualKeyCode=vk, modifiers=mods)
        self.cdp.call("Input.dispatchKeyEvent", type="keyUp", key=name, code=code,
                      windowsVirtualKeyCode=vk, modifiers=mods)

    def click(self, x, y):
        for t in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.cdp.call("Input.dispatchMouseEvent", type=t, x=x, y=y, button="left", clickCount=1)

    def center(self, selector):
        r = self.js("(function () { var r = document.querySelector(%r).getBoundingClientRect();"
                    " return [r.left + r.width / 2, r.top + r.height / 2]; })()" % selector)
        return r[0], r[1]

    def call_until(self, method, event, **params):
        """Call `method` and return the params of the first `event` that
        arrives with or after its reply (None if none comes)."""
        import json
        cdp, found = self.cdp, None
        for i in range(20):
            cdp.next_id += 1
            mid = cdp.next_id
            cdp.ws.send_text(json.dumps({"id": mid, "method": method if i == 0 else "Runtime.evaluate",
                                         "params": params if i == 0 else {"expression": "1"}}))
            while True:
                msg = json.loads(cdp.ws.recv_text())
                if msg.get("method") == event and found is None:
                    found = msg["params"]
                if msg.get("id") == mid:
                    break
            if found is not None:
                return found
            time.sleep(0.05)
        return None

    def shot(self, name):
        import base64
        out = os.environ.get("PM_SHOTS_DIR")
        if not out:
            return
        data = self.cdp.call("Page.captureScreenshot", format="png")["data"]
        with open(os.path.join(out, name + ".png"), "wb") as f:
            f.write(base64.b64decode(data))


BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
SLUGS = {}


def prepare(conn):
    """Extra demo data the checks below need, on top of board_shots.seed()."""
    from pmtool import comments, db, relations, triage
    tasks = db.list_tasks(conn, "demo")
    SLUGS.update({t["slug"][:3]: t["slug"] for t in tasks})
    comments.add_comment(conn, "demo", SLUGS["t05"], "First thought.")
    comments.add_comment(conn, "demo", SLUGS["t05"], "Second thought.")
    comments.add_comment(conn, "demo", SLUGS["t06"], "Only one here.")
    comments.add_comment(conn, "demo", SLUGS["t08"], "A comment on task eight.")
    relations.set_parent(conn, "demo", SLUGS["t09"], SLUGS["t10"])
    # t01 is done, in the closed (hidden) sprint "Foundations".
    triage.add_item(conn, "demo", "Found in old work", "Detail.", source="worker", from_task=SLUGS["t01"])


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestGoKeysInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)
        cls.b.size(1280, 800)

    def setUp(self):
        self.b.open("/")
        # Focus a card that has a transcript (T) so a card key could fire.
        self.b.js("document.querySelector('#board .card .card-title').focus()")

    def hint(self):
        return self.b.js("(function () { var h = document.querySelector('.go-hint');"
                         " return h && !h.hidden ? h.textContent : ''; })()")

    def test_g_shows_the_hint_and_t_always_opens_triage(self):
        b = self.b
        b.key("g")
        # Every page's letter, sorted by name; features add letters (N
        # Insights, K Knowledge base, R Roadmap...), so check the ones this
        # test is about and the order, not the whole list.
        h = self.hint()
        self.assertTrue(h.startswith("G… "), h)
        entries = h[len("G… "):].split(", ")  # pass 2: gaps read as ", ", not " · "
        for want in ("I Inbox", "S Settings", "T Triage"):
            self.assertIn(want, entries)
        names = [e.split(" ", 1)[1] for e in entries]
        self.assertEqual(names, sorted(names, key=str.lower))
        b.shot("go-hint")
        b.key("t")
        b.wait("location.pathname === '/triage'")
        self.assertEqual(self.hint(), "")
        self.assertFalse(b.js("!!document.querySelector('dialog[open]')"))  # no transcript

    def test_g_then_s_opens_settings_not_the_status_menu(self):
        b = self.b
        b.key("g")
        b.key("s")
        b.wait("location.pathname.indexOf('/settings') === 0")
        self.assertFalse(b.js("!!document.querySelector('.move-menu:not([hidden]), [role=menu]:not([hidden])')"))

    def test_escape_cancels_and_the_next_key_is_a_card_key_again(self):
        b = self.b
        b.key("g")
        b.key("Escape")
        self.assertEqual(self.hint(), "")
        # The card is still focused; T now goes to the card (transcript or its note).
        b.key("t")
        time.sleep(0.3)
        self.assertEqual(b.js("location.pathname"), "/")

    def test_waiting_cancels(self):
        b = self.b
        b.key("g")
        time.sleep(1.2)
        self.assertEqual(self.hint(), "")
        b.key("i")
        time.sleep(0.3)
        self.assertEqual(b.js("location.pathname"), "/")

    def test_other_keys_end_the_sequence_and_work_as_usual(self):
        b = self.b
        b.key("g")
        b.key("x")
        self.assertEqual(self.hint(), "")
        b.key("i")
        time.sleep(0.3)
        self.assertEqual(b.js("location.pathname"), "/")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestBackForwardViewInChrome(unittest.TestCase):
    """Back/forward re-applies the entry's saved view, not only its filters."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls)
        cls.b.size(1280, 800)

    def test_back_restores_the_view_and_its_display(self):
        b = self.b
        b.open("/?project=demo")
        b.js("import('/core.js').then(c => c.api('POST', '/api/views/demo', {name: 'Grouped',"
             " definition: {pri: ['P0', 'P1'], display: {group: 'priority'}}}))"
             ".then(() => import('/views.js')).then(v => v.loadViews('demo'))")
        b.wait("import('/views.js').then(v => v.savedViews().length === 1)")
        b.js("import('/views.js').then(v => v.applyView(v.viewById(v.savedViews()[0].id)))")
        b.wait("document.getElementById('board').dataset.group === 'priority'")
        b.wait("location.search.indexOf('view=Grouped') >= 0")
        # Another entry, where the view is changed back to All tasks.
        b.js("import('/core.js').then(c => c.go('/squad/web?project=demo'))")
        b.wait("location.pathname === '/squad/web'")
        b.js("import('/views.js').then(v => v.applyView(v.viewById('b:all')))")
        b.wait("!document.getElementById('board').dataset.group")
        b.js("history.back()")
        b.wait("location.pathname === '/'")
        b.wait("document.getElementById('board').dataset.group === 'priority'")
        self.assertEqual(b.js("import('/views.js').then(v => v.currentView().name)"), "Grouped")
        self.assertIn("view=Grouped", b.js("location.search"))
        # And forward: All tasks again, with the user's own display options.
        b.js("history.forward()")
        b.wait("location.pathname === '/squad/web'")
        b.wait("!document.getElementById('board').dataset.group")
        self.assertEqual(b.js("import('/views.js').then(v => v.currentView().name)"), "All tasks")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestBoardChecksInChrome(unittest.TestCase):
    """The smaller leftovers, on one served demo board."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, prepare=prepare)
        cls.b.size(1280, 900)

    def setUp(self):
        self.b.open("/?project=demo")
        self.addCleanup(self.b.js, "import('/display.js').then(m => m.resetDisplay())")

    def test_comment_chip_has_a_display_toggle(self):
        b = self.b
        sel = ".card .comment-chip"
        b.wait("document.querySelectorAll('#board %s').length >= 2" % sel)
        self.assertNotEqual(b.js("getComputedStyle(document.querySelector('#board %s')).display" % sel), "none")
        b.js("document.querySelector('.display-btn').click()")
        b.wait("!!document.getElementById('display-f-comments')")
        label = b.js("document.getElementById('display-f-comments').closest('label').textContent.trim()")
        self.assertEqual(label, "Comments")
        b.js("document.getElementById('display-f-comments').click()")
        b.wait("document.getElementById('board').getAttribute('data-hide') === 'comments'")
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#board %s')).display" % sel), "none")
        b.key("Escape")

    def test_a_chained_task_never_shows_the_previous_thread(self):
        b = self.b
        t08, t11 = SLUGS["t08"], SLUGS["t11"]
        b.js("import('/core.js').then(c => c.ui.openDetail(c.state.tasks.filter(t => t.slug === %r)[0].id))" % t08)
        b.wait("document.getElementById('detail-thread').textContent.indexOf('A comment on task eight.') >= 0")
        # Hold back t11's answers, so the sheet stays in its loading state.
        b.js("(() => { var f = window.fetch; window.fetch = function (u, o) {"
             " if (String(u).indexOf(%r) >= 0) return new Promise(r => setTimeout(r, 1500)).then(() => f(u, o));"
             " return f(u, o); }; })()" % t11)
        b.js("document.querySelector('#detail-blocks button, #detail-blocks a').click()")  # t11
        b.wait("document.getElementById('detail-title').textContent.length > 0")
        time.sleep(0.2)
        thread = b.js("document.getElementById('detail-thread').textContent")
        self.assertNotIn("A comment on task eight.", thread)
        self.assertIn("Loading", thread)
        b.wait("document.getElementById('detail-thread').textContent.indexOf('Loading') < 0", timeout=6)
        b.key("Escape")

    def task_id(self, prefix):
        return self.b.js("import('/core.js').then(c => c.state.tasks.filter(t => t.slug === %r)[0].id)"
                         % SLUGS[prefix])

    def test_u_on_a_card_opens_its_parent(self):
        b = self.b
        child, parent = self.task_id("t09"), self.task_id("t10")
        b.wait("!!document.querySelector('#board .card[data-id=\"%s\"] .rel-parent-link')" % child)
        # The line stays out of the Tab order (one tab stop per card).
        self.assertEqual(b.js("document.querySelector('#board .card[data-id=\"%s\"] .rel-parent-link').tabIndex"
                              % child), -1)
        b.js("document.querySelector('#board .card[data-id=\"%s\"] .card-title').focus()" % child)
        b.key("u")
        b.wait("document.getElementById('detail').open")
        self.assertEqual(b.js("import('/core.js').then(c => c.state.openId)"), parent)
        b.key("Escape")
        b.wait("!document.getElementById('detail').open")
        # And the card menu lists it.
        b.open("/?project=demo")
        b.wait("!!document.querySelector('#board .card[data-id=\"%s\"] .card-title')" % child)
        b.js("document.querySelector('#board .card[data-id=\"%s\"] .card-title').focus()" % child)
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="F10", code="F10", windowsVirtualKeyCode=121,
                   modifiers=8)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="F10", code="F10", windowsVirtualKeyCode=121,
                   modifiers=8)
        b.wait("[...document.querySelectorAll('[role=menuitem]')].some(x => x.dataset.act === 'parent')")
        label = b.js("[...document.querySelectorAll('[role=menuitem]')].filter(x => x.dataset.act === 'parent')[0]"
                     ".textContent")
        self.assertIn("Open parent: ", label)
        b.key("Escape")

    def test_triage_reaches_a_task_in_a_hidden_closed_sprint(self):
        b = self.b
        b.js(SHOW_CLOSED_OFF)
        b.open("/triage?project=demo")
        b.wait("!!document.querySelector('#triage-pane .triage-task')")
        title = b.js("import('/core.js').then(c => c.state.tasks.filter(t => t.slug === %r)[0].title)" % SLUGS["t01"])
        b.js("document.querySelector('#triage-pane .triage-task').click()")
        b.wait("document.getElementById('detail').open")
        self.assertEqual(b.js("document.getElementById('detail-title').textContent"), title)
        b.key("Escape")
        b.wait("!document.getElementById('detail').open")
        # The duplicate picker finds it too.
        b.js("document.querySelector('#triage-pane [data-action=duplicate]').click()")
        b.wait("!!document.getElementById('rel-picker-q')")
        b.js("(q => { q.value = %r; q.dispatchEvent(new Event('input')); })(document.getElementById('rel-picker-q'))"
             % SLUGS["t01"])
        b.wait("document.getElementById('rel-picker-list').textContent.indexOf(%r) >= 0" % title)
        b.key("Escape")


# "Show closed" back to its default (off): the pref (static/prefs.js) and the
# page's local copy of it.
SHOW_CLOSED_OFF = ("fetch('/api/prefs', {method: 'PUT', headers: {'Content-Type': 'application/json',"
                   " 'X-PM-Token': document.querySelector('meta[name=pm-write-token]').content},"
                   " body: JSON.stringify({scope: 'global', key: 'board.show-closed', value: null})})"
                   ".then(() => localStorage.removeItem('pm-prefs'))")


def prepare_archive(conn):
    """12 tasks done long ago (archived after the default 14 days)."""
    from pmtool import db
    old = "2025-01-01T00:00:00Z"
    for i in range(12):
        slug = "old-%02d" % i
        db.add_task(conn, "demo", slug, "Old finished work %d" % i, sprint="Board polish")
        db.update_task(conn, "demo", slug, status="done")
        tid = db.get_task(conn, "demo", slug)["id"]
        with conn:
            conn.execute("UPDATE events SET ts = ? WHERE task_id = ?", (old, tid))
            conn.execute("UPDATE tasks SET updated = ?, created = ? WHERE id = ?", (old, old, tid))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestArchivedInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, prepare=prepare_archive)

    def setUp(self):
        self.b.open("/?project=demo")
        self.b.js("sessionStorage.clear()")
        self.b.js(SHOW_CLOSED_OFF)

    def done_lane(self):
        return "#board > .lane.done"

    def test_show_archived_shows_them_all(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.wait("!!document.getElementById('archive-show')")
        self.assertEqual(b.js("document.getElementById('archive-show').getAttribute('aria-label')"),
                         "Show 12 archived tasks")
        b.js("document.getElementById('archive-show').click()")
        b.wait("document.getElementById('archive-show').textContent === 'Hide'")
        titles = b.js("[...document.querySelectorAll('%s .card .card-title')].map(x => x.textContent)"
                      % self.done_lane())
        self.assertEqual(sum(1 for t in titles if t.startswith("Old finished work")), 12)
        b.shot("archived-shown")
        b.js("document.getElementById('archive-show').click()")
        b.wait("document.getElementById('archive-show').textContent === 'Show'")

    def test_note_never_ends_a_line_with_its_separator(self):
        b = self.b
        for w in (1024, 1280, 1440, 1920):
            b.size(w, 900)
            b.open("/?project=demo")
            b.js("(s => { s.value = ''; s.dispatchEvent(new Event('change')); })(document.getElementById('sprint'))")
            b.wait("!!document.getElementById('archive-note')")
            geo = b.js("""(() => {
              var n = document.getElementById('archive-note'), p = n.querySelectorAll('.archive-part'),
                  s = n.querySelector('.archive-sep'), r = x => x.getBoundingClientRect();
              return { both: !p[0].hidden && !p[1].hidden, sepShown: getComputedStyle(s).display !== 'none',
                       a: r(p[0]).top, sep: r(s).top, c: r(p[1]).top, w: r(n).width };
            })()""")
            self.assertTrue(geo["both"], geo)
            if geo["sepShown"]:
                self.assertEqual(geo["a"], geo["c"], (w, geo))
            # Nothing sticks out of the lane.
            self.assertTrue(b.js("(n => n.scrollWidth <= n.clientWidth)(document.getElementById('archive-note'))"), w)
            b.js("document.getElementById('archive-note').scrollIntoView({block: 'center'})")
            b.shot("archive-note-%d" % w)
        # A wide lane (the list layout): one line, with the separator.
        b.js("import('/display.js').then(m => m.setDisplay({layout: 'list'}))")
        b.wait("document.getElementById('board').dataset.layout === 'list'")
        self.assertEqual(b.js("getComputedStyle(document.querySelector('#archive-note .archive-sep')).display"), "inline-block")  # pass 2: a gap (.meta-gap), not " · "
        self.assertEqual(b.js("[...document.querySelectorAll('#archive-note .archive-part')]"
                              ".map(x => x.getBoundingClientRect().top).filter((v, i, a) => a.indexOf(v) === i).length"), 1)
        b.js("import('/display.js').then(m => m.resetDisplay())")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestBulkInChrome(unittest.TestCase):
    """Multi-card drag with Chrome's own drag machinery (a real pointer
    press, move and drop, not scripted DragEvents), and the confirm row
    never overlapping the undo toast."""

    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=40)

    def select(self, status, n):
        return self.b.js("""(async () => {
          const c = await import('/core.js'), be = await import('/bulk-edit.js');
          be.clearSelection(true);
          const ids = [...document.querySelectorAll('#board > .lane.%s .card')].slice(0, %d).map(n => n.dataset.id);
          ids.forEach(id => be.toggleCard(id));
          return ids; })()""" % (status, n))

    def test_drag_selected_cards_with_a_real_pointer(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        ids = self.select("review", 3)
        self.assertEqual(len(ids), 3)
        b.wait("document.querySelectorAll('#board .card.bulk-selected').length === 3")
        b.js("document.querySelector('#board > .lane.done').scrollIntoView({block: 'start'})")
        x, y = b.center("#board .card[data-id='%s'] .drag-handle" % ids[0])
        tx, ty = b.center("#board > .lane.done")
        b.cdp.call("Input.setInterceptDrags", enabled=True)
        self.addCleanup(b.cdp.call, "Input.setInterceptDrags", enabled=False)
        b.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        b.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
        drag = b.call_until("Input.dispatchMouseEvent", "Input.dragIntercepted",
                            type="mouseMoved", x=x + 30, y=y + 10, button="left")
        self.assertIsNotNone(drag, "Chrome did not start a drag")
        types = [i["mimeType"] for i in drag["data"]["items"]]
        self.assertIn("application/x-pm-task", types)
        self.assertEqual(b.js("[...document.querySelectorAll('#board .card.bulk-dragging')].map(c => c.dataset.id).sort()"),
                         sorted(ids))
        for kind in ("dragEnter", "dragOver", "drop"):
            b.cdp.call("Input.dispatchDragEvent", type=kind, x=tx, y=ty, data=drag["data"])
        b.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=tx, y=ty, button="left", clickCount=1)
        b.wait("import('/core.js').then(c => %s.every(id => c.state.tasks.filter(t => t.id === id)[0].status === 'done'))"
               % json_list(ids))
        self.assertEqual(b.js("document.querySelectorAll('#board .card.bulk-dragging').length"), 0)
        b.wait("document.getElementById('undo-text').textContent.indexOf('3 tasks') >= 0")

    def test_confirm_row_and_toast_never_overlap(self):
        b = self.b
        geo = """(() => { const r = s => { const n = document.querySelector(s);
          if (!n || n.hidden || getComputedStyle(n).display === 'none') return null;
          const x = n.getBoundingClientRect(); return [x.top, x.bottom, x.left, x.right]; };
          return { bar: r('.bulk-bar'), confirm: r('.bulk-confirm'), toast: r('#undo-toast') }; })()"""

        def apart(g, w):
            self.assertIsNotNone(g["bar"], w)
            self.assertIsNotNone(g["toast"], w)
            bar, toast = g["bar"], g["toast"]
            self.assertTrue(toast[1] <= bar[0] or bar[1] <= toast[0] or toast[3] <= bar[2] or bar[3] <= toast[2],
                            (w, g))

        for w, h in ((1440, 900), (1024, 768), (390, 844)):
            b.size(w, h)
            b.open("/?project=demo")
            ids = b.js("""(async () => { const be = await import('/bulk-edit.js'); be.clearSelection(true);
              const ids = [...document.querySelectorAll('#board > .lane:not(.review) .card')].slice(0, 13)
                .map(n => n.dataset.id); ids.forEach(id => be.toggleCard(id)); return ids; })()""")
            self.assertEqual(len(ids), 13)
            b.js("""(async () => { const u = await import('/undo.js'), be = await import('/bulk-edit.js'),
                 bw = await import('/bulk-write.js'); u.say('An earlier edit');
                 bw.batchEdit(be.selectedIds(), {status: 'review'}); })()""")
            b.wait("!document.querySelector('.bulk-confirm').hidden")
            time.sleep(0.4)  # the bar's height reaches --bulk-h through a ResizeObserver
            g = b.js(geo)
            self.assertIsNotNone(g["confirm"], w)
            self.assertIn("Move 13 tasks to Review?", b.js("document.querySelector('.bulk-confirm-text').textContent"))
            apart(g, w)
            b.shot("bulk-confirm-%d" % w)
            b.js("document.querySelector('.bulk-confirm button:not(.bulk-ok)').click()")


def json_list(ids):
    import json
    return json.dumps(ids)


if __name__ == "__main__":
    unittest.main()
