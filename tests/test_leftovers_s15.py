"""Sprint 14 leftovers (leftovers-s15): small fixes, one test class each.

The Chrome checks need PM_BROWSER_TESTS=1 (and Chrome); each sets its
window size first."""

import json
import os
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, prepare as demo_extras
from tests.test_board_leftovers_4 import Browser

read = board_files.read
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SHOWN = "(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
RECT = "(s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })(%s)"


# ------------------------------------------------------------ README_AGENTS.md's keyboard shortcuts

STOP = {"the", "and", "a", "an", "or", "to", "of", "in", "on", "its", "it", "for", "with", "then", "that", "this",
        "you", "your", "one", "all", "them", "is", "are", "by", "at", "as", "from", "there", "same", "what"}
NAMES = {"⌘": "cmd", "command": "cmd", "escape": "esc", "control": "ctrl"}
KEYWORDS = {"esc", "enter", "space", "tab", "home", "end", "shift", "ctrl", "cmd", "alt", "menu", "f10",
            "←", "→", "↑", "↓"}


def _key(k):
    k = k.strip().lower()
    return NAMES.get(k, k)


def shortcut_rows():
    """[(section, [key, ...], meaning)] for every <dt>/<dd> of the
    shortcuts dialog (static/shortcuts/*.html)."""
    import html as h
    from pmtool import board_assets
    from pmtool.plugins.keys import DT_RE, KBD_RE, _text
    out = []
    for _, title, entries in board_assets.shortcut_sections(board_assets.STATIC_DIR):
        for line in entries:
            m = DT_RE.match(line)
            if m:
                keys = [_key(h.unescape(k)) for k in KBD_RE.findall(m.group(1))]
                out.append((_text(title), keys, _text(m.group(2))))
    return out


def readme_section():
    # README_AGENTS.md as generated from reference/ (CONTRIBUTING: a branch's own rows count).
    import importlib.util
    spec = importlib.util.spec_from_file_location("reference", os.path.join(ROOT, "scripts", "reference.py"))
    reference = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reference)
    text = reference.agents_text(ROOT)
    start = text.index("### Keyboard shortcuts")
    return text[start:text.index("\n### ", start + 1)]


def _tokens(text):
    """The keys named in backticks in `text`."""
    out = set()
    for span in re.findall(r"`([^`]+)`", text):
        if span == "/":
            out.add("/")
            continue
        for part in re.split(r"[+/\s–-]+", span):
            if not part:
                continue
            if part.startswith("⌘") and len(part) > 1:
                out.update(("cmd", part[1:].lower()))
            else:
                out.add(_key(part))
    return out


def readme_clauses(section=None):
    """[(keys, words, lead key, text)] for each clause (split at ';' and
    sentence ends) of each bullet of README_AGENTS.md's Keyboard shortcuts
    section; the lead key is the single key a clause starts with ("`C`
    opens ...")."""
    out = []
    for bullet in re.findall(r"^- (.*)$", section or readme_section(), flags=re.M):
        for clause in re.split(r";\s|\.\s(?=[A-Z`])", bullet):
            lead = re.match(r"^(?:\*\*[^*]*\*\*[^`]*)?`([^`]+)` (?=[a-z])(?!then\b)", clause)
            out.append((_tokens(clause), set(re.findall(r"[a-z0-9]+", clause.lower())),
                        {_key(lead.group(1))} if lead and len(lead.group(1)) == 1 else set(), clause))
    return out


def _meaning(dd):
    """The significant words of the dialog's one-line meaning, up to the
    first bracket, colon or semicolon."""
    lead = re.split(r"[(:;]", dd)[0]
    return [w for w in re.findall(r"[a-z0-9]+", lead.lower()) if len(w) >= 3 and w not in STOP]


def _has(words, w):
    return any(x[:5] == w[:5] if len(w) >= 5 else x == w or x.startswith(w) for x in words)


def row_problems(row, clauses):
    """None when a clause names every key of the row and at least half of
    the words of its meaning; else what is missing."""
    section, keys, dd = row
    want = _meaning(dd)
    best = None
    for tokens, words, _, _ in clauses:
        if not set(keys) <= tokens:
            continue
        hit = sum(1 for w in want if _has(words, w))
        if 2 * hit >= len(want):
            return None
        best = max(best or 0, hit)
    return "%s: %s %r (%s)" % (section, "+".join(keys), dd, "keys not named in one clause" if best is None else
                                "meaning not there")


def clause_problems(rows, clauses):
    """README clauses that start with keys the dialog lists (exactly those
    keys on one of its rows) but say something none of those rows says."""
    out = []
    for _, words, lead, clause in clauses:
        same = [r for r in rows if lead and set(r[1]) == lead]
        if same and not any(2 * sum(1 for w in _meaning(r[2]) if _has(words, w)) >= len(_meaning(r[2])) for r in same):
            out.append(clause)
    return out


def stale_keys(rows, section=None):
    """Keys README_AGENTS.md's section names that the dialog doesn't."""
    known = set()
    for _, keys, _ in rows:
        known.update(keys)
    named = set()
    for span in re.findall(r"`([^`]+)`", section or readme_section()):
        parts = [p for p in re.split(r"[+/\s–-]+", span) if p]
        if parts and all(len(p) == 1 or _key(p) in KEYWORDS or (p.startswith("⌘") and len(p) == 2) for p in parts):
            named |= _tokens("`%s`" % span)
    return sorted(named - known)


class TestReadmeShortcutsAgreeWithTheDialog(unittest.TestCase):
    """README_AGENTS.md's Keyboard shortcuts and the board's shortcuts dialog
    (static/shortcuts/*.html) can't drift: every dialog row's keys are named
    in one README clause with at least half the words of its one-line
    meaning; a README clause starting with a key the dialog lists says what
    the dialog says; and the README names no key the dialog doesn't."""

    def setUp(self):
        self.rows = shortcut_rows()
        self.assertGreater(len(self.rows), 50)

    def test_every_dialog_row_is_in_the_readme(self):
        clauses = readme_clauses()
        self.assertEqual([p for p in (row_problems(r, clauses) for r in self.rows) if p], [])

    def test_readme_clauses_say_what_the_dialog_says(self):
        self.assertEqual(clause_problems(self.rows, readme_clauses()), [])

    def test_no_key_the_dialog_does_not_list(self):
        self.assertEqual(stale_keys(self.rows), [])

    def test_one_anywhere_bullet(self):
        self.assertEqual(readme_section().count("- **Anywhere:**"), 1)

    def test_catches_drift(self):
        old = readme_section() + "\n- **Anywhere:** `C` opens the New task form; `Y` yanks the card.\n"
        self.assertEqual(clause_problems(self.rows, readme_clauses(old)), ["**Anywhere:** `C` opens the New task form"])
        self.assertEqual(stale_keys(self.rows, old), ["y"])
        gone = [r for r in self.rows if r[1] == ["m"]][0]
        self.assertIsNotNone(row_problems(gone, readme_clauses(readme_section().replace("`M`", "`W`"))))


# ------------------------------------------------------------ Simple view and hidden controls

class TestSimpleViewDecisionsDocumented(unittest.TestCase):
    def test_direction_md(self):
        with open(os.path.join(ROOT, "docs", "design", "direction.md"), encoding="utf-8") as f:
            text = " ".join(f.read().split())
        self.assertIn("a needs-you card keeps its `--you` left edge", text)
        self.assertIn("the card's project tag stays hidden", text)


class TestSimpleViewAnchorsWired(unittest.TestCase):
    """The popovers whose buttons Simple view hides anchor to (and give focus
    back to) the visible Simple view button: simple-view.js's anchorFor()."""

    def test_anchor_for_is_used(self):
        self.assertIn("export function anchorFor(", read("simple-view.js"))
        self.assertIn("ui.anchorFor = anchorFor;", read("simple-view.js"))
        for f in ("display-ui.js", "views-menu.js", "requests.js"):
            with self.subTest(f=f):
                self.assertIn("ui.anchorFor ? ui.anchorFor(", read(f))

    def test_requests_panel_shows_while_open(self):
        css = read("css/680-simple-view-popovers.css")
        self.assertIn("#requests-panel:not([hidden])", css)

    def test_show_activity_not_offered_in_simple_view(self):
        self.assertIn('!document.documentElement.hasAttribute("data-simple")', read("cmdk.js"))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSimpleViewHiddenControlsInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20, prepare=demo_extras)

    def setUp(self):
        self.b.size(1440, 900)
        self.b.open("/?project=demo")
        self.b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        self.b.wait("document.documentElement.hasAttribute('data-simple')")
        self.b.js("document.activeElement && document.activeElement.blur(), 1")

    def tearDown(self):
        self.b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
        time.sleep(0.6)

    def shown(self, sel):
        return self.b.js(SHOWN % json.dumps(sel))

    def under(self, pop, anchor):
        p, a = self.b.js(RECT % json.dumps(pop)), self.b.js(RECT % json.dumps(anchor))
        self.assertGreaterEqual(p[1], a[3], (pop, p, anchor, a))  # below the button
        self.assertLess(p[1] - a[3], 16, (pop, p, anchor, a))
        self.assertGreater(p[0], 8.5 if a[0] > 400 else -1, (pop, p, anchor, a))  # not at the left edge

    def check_popover(self, open_it, pop, anchor):
        b = self.b
        open_it()
        b.wait("(s => { const n = document.querySelector(s); return !!n && !n.hidden; })(%s)" % json.dumps(pop))
        self.assertTrue(self.shown(pop))
        self.under(pop, anchor)
        b.key("Escape")
        b.wait("!document.querySelector(%s) || document.querySelector(%s).hidden" % (json.dumps(pop), json.dumps(pop)))
        self.assertEqual(b.js("'#' + document.activeElement.id"), anchor)

    def test_display_popover_shift_v(self):
        self.assertFalse(self.shown("#display-btn"))
        self.check_popover(lambda: self.b.key("V", shift=True), "#display-pop", "#simple-toggle")

    def test_views_popover_v(self):
        self.assertFalse(self.shown("#views-btn"))
        self.check_popover(lambda: self.b.key("v"), "#views-pop", "#simple-toggle")

    def test_requests_panel_from_the_command_menu(self):
        b = self.b
        self.assertFalse(self.shown("#requests-toggle"))

        def run():
            b.js("document.getElementById('cmdk-open').click(), 1")
            b.wait("document.getElementById('cmdk').open")
            b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'show requests'; q.dispatchEvent(new Event('input')); return 1; })()")
            b.wait("document.getElementById('cmdk-list').textContent.includes('Show requests to the PM')")
            b.key("Enter")
        run()
        b.wait("!document.getElementById('requests-panel').hidden")
        self.assertTrue(self.shown("#requests-panel"))
        b.key("Escape")
        b.wait("document.getElementById('requests-panel').hidden")
        # The header's Ask the PM button stands in for Requests
        # (leftovers-s15-b: simple-view.js's anchorFor()).
        self.assertEqual(b.js("document.activeElement.id"), "ask-head")

    def test_tablet_anchors_to_the_header_button(self):
        b = self.b
        b.size(900, 800)
        time.sleep(0.3)
        self.assertTrue(self.shown("#simple-head"))
        self.check_popover(lambda: b.key("V", shift=True), "#display-pop", "#simple-head")

    def test_pages_still_open(self):
        b = self.b
        for letter, view in (("i", "#inbox-view"), ("t", "#triage-view"), ("n", "#insights-view")):
            with self.subTest(page=view):
                b.open("/?project=demo")
                b.key("g")
                b.key(letter)
                b.wait("(s => { const n = document.querySelector(s); return !!n && n.getClientRects().length > 0; })(%s)"
                       % json.dumps(view))
                self.assertTrue(self.on())

    def test_no_show_activity_command(self):
        b = self.b
        b.js("document.getElementById('cmdk-open').click(), 1")
        b.wait("document.getElementById('cmdk').open")
        b.js("(() => { const q = document.getElementById('cmdk-q'); q.value = 'activity'; q.dispatchEvent(new Event('input')); return 1; })()")
        time.sleep(0.3)
        self.assertNotIn("Show Activity", b.js("document.getElementById('cmdk-list').textContent"))
        b.key("Escape")

    def on(self):
        return self.b.js("document.documentElement.hasAttribute('data-simple')")

    def test_needs_you_edge_stays_project_tag_hidden(self):
        """The PM's two Simple view decisions (docs/design/direction.md)."""
        b = self.b
        edge = ("(() => { const c = document.querySelector('#board .card.you');"
                " return c && [getComputedStyle(c).borderLeftWidth, getComputedStyle(c).borderLeftColor,"
                " getComputedStyle(document.documentElement).getPropertyValue('--you')]; })()")
        w, color, _ = b.wait(edge)
        self.assertEqual(w, "3px")
        b.js("import('/simple-view.js').then(m => m.setSimpleView(false, true))")
        b.wait("!document.documentElement.hasAttribute('data-simple')")
        self.assertEqual(b.js(edge)[1], color)  # the same purple as with Simple view off
        b.js("(() => { const s = document.getElementById('project'); s.value = ''; s.dispatchEvent(new Event('change')); return 1; })()")
        b.wait("!!document.querySelector('#board .card .proj')")
        self.assertTrue(self.shown("#board .card .proj"))
        b.js("import('/simple-view.js').then(m => m.setSimpleView(true, true))")
        b.wait("document.documentElement.hasAttribute('data-simple')")
        self.assertFalse(b.js("[...document.querySelectorAll('#board .card .proj')].some(n => n.getClientRects().length)"))


# ------------------------------------------------------------ PM_REQUEST is not inherited

class TestPmRequestNotInherited(unittest.TestCase):
    """PM_REQUEST tags the tasks a request's assistant files; a squad lead or
    pm worker started from a session that has it must not carry it."""

    def test_in_the_drop_list(self):
        from pmtool import request_goal, squad_runtime
        self.assertIn(request_goal.ENV, squad_runtime.ENV_DROP)

    def test_lead_env_drops_it(self):
        from pmtool import squad_runtime
        env, overrides, dropped = squad_runtime.lead_env({"PM_REQUEST": "demo:3", "PATH": "/bin"})
        self.assertNotIn("PM_REQUEST", env)
        self.assertIn("PM_REQUEST", dropped)
        self.assertEqual(env["PATH"], "/bin")

    def test_the_assistant_env_starts_without_it(self):
        from unittest import mock
        from pmtool import assistant
        with mock.patch.dict(os.environ, {"PM_REQUEST": "demo:3"}):
            self.assertNotIn("PM_REQUEST", assistant.env_for("/tmp/x.db"))


from tests import test_worker_runtime as _twr  # noqa: E402  (module imports: their tests don't run twice)
from tests import test_request_assistant as _tra  # noqa: E402


class TestWorkerLaunchDropsPmRequest(_twr.WorkerCase):
    def test_dry_run(self):
        from unittest import mock
        with mock.patch.dict(os.environ, {"PM_REQUEST": "demo:3"}):
            d = json.loads(self.ok(*self.P, "--json", "worker", "launch", "t1", "--brief", self.brief, "--dry-run"))
        self.assertIn("PM_REQUEST", d["env_dropped"])
        self.assertNotIn("PM_REQUEST", d["env_set"])


class TestAssistantSetsItsOwnPmRequest(_tra.CLICase):
    """The assistant started from a session that has another request's
    PM_REQUEST tags the task it files with its own request."""

    def test_its_own_request(self):
        from unittest import mock
        from pmtool import db
        with mock.patch.dict(os.environ, {"PM_REQUEST": "demo:999"}):
            rid = self.add("Offline please [goalhidden]")
            self.settle("demo", rid)
        conn = db.connect()
        self.addCleanup(conn.close)
        adds = [e for e in db.list_events(conn, "demo", limit=50)
                if e["kind"] == "task_add" and e["data"].get("slug") == "offline-cache-r%d" % rid]
        self.assertEqual([e["data"].get("source") for e in adds], ["request:%d" % rid])

# ------------------------------------------------------------ handler errors don't echo generated values

from tests import test_cli as _tc  # noqa: E402

RANDOM = "Zx9kQ2mPw7vLr4Tb"


class TestElide(unittest.TestCase):
    def test_messages(self):
        from pmtool import usage_mask
        cases = {
            "no task 'zx9kq2mpw7vlr4tb' in project 'demo'": "no task '[masked]' in project 'demo'",
            "no model '%s' (see pm model list)" % RANDOM: "no model '[masked]' (see pm model list)",
            "bad value %s." % RANDOM: "bad value [masked].",
            "token ghp_" + "a1B2" * 9: "token [masked]",
            "PM_PLUGIN_TRUST=1 is ignored": "PM_PLUGIN_TRUST=1 is ignored",
            "set X_KEY=%s first" % RANDOM: "set X_KEY=[masked] first",
        }
        for given, want in cases.items():
            self.assertEqual(usage_mask.elide(given), want, given)

    def test_ordinary_values_stay(self):
        from pmtool import usage_mask
        for msg in ("no task 'fix-login-2fa' in project 'servicepm'",
                    "no model 'claude-opus-4-5-20251101' (see pm model list)",
                    "sprint 'Sprint 12' is closed", "see /Users/me/projects/x/pmtool/cli.py",
                    "https://example.com/a/b?c=1 is not reachable", "commit 8606b5e is not on main",
                    "2026-11-27T10:00:00Z is in the past", "--status must be one of backlog, todo"):
            self.assertEqual(usage_mask.elide(msg), msg)


class TestHandlerErrorsMasked(_tc.CLITestCase):
    def test_text_and_json(self):
        code, out, err = self.run_pm("-p", "demo", "task", "show", RANDOM)
        self.assertEqual(code, 2)
        self.assertIn("pm: error: no task '[masked]' in project 'demo'", err)
        self.assertNotIn(RANDOM.lower(), err.lower())
        code, out, err = self.run_pm("-p", "demo", "--json", "task", "show", RANDOM)
        self.assertEqual(json.loads(out), {"error": "no task '[masked]' in project 'demo'"})
        code, out, err = self.run_pm("model", "show", RANDOM)
        self.assertEqual(code, 2)
        self.assertNotIn(RANDOM, err + out)
        self.assertIn("[masked]", err)

    def test_slug_stays(self):
        code, out, err = self.run_pm("-p", "demo", "task", "show", "fix-login-2fa")
        self.assertIn("no task 'fix-login-2fa'", err)


# ------------------------------------------------------------ deleting a sprint: views and snoozes

class TestSprintDeleteViewsAndSnoozes(_tc.CLITestCase):
    def setUp(self):
        super().setUp()
        self.repo = self.make_repo("demo")
        self.P = ("-p", "demo", "--repo", self.repo)
        self.ok(*self.P, "task", "add", "a", "A")
        self.ok(*self.P, "sprint", "add", "Next")
        self.ok(*self.P, "sprint", "add", "After")

    def conn(self):
        from pmtool import db
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def snoozed(self, title):
        item = self.j(*self.P, "triage", "add", title, "--detail", "Seen in CI")
        iid = item.get("id") or item["item"]["id"]
        self.ok(*self.P, "triage", "snooze", str(iid), "--until", "next-sprint")
        return iid

    def item(self, iid):
        from pmtool import triage
        return triage.get_item(self.conn(), "demo", iid)

    def test_views_reported_snoozes_moved(self):
        self.ok(*self.P, "view", "add", "Next up", "--definition", json.dumps({"sprint": "Next"}))
        self.ok(*self.P, "view", "add", "All", "--definition", json.dumps({"sprint": ""}))
        iid = self.snoozed("Flaky test")
        self.assertEqual(self.item(iid)["snoozed_until"], "sprint:Next")
        out = self.j(*self.P, "sprint", "delete", "Next")
        self.assertEqual([v["name"] for v in out["views"]], ["Next up"])
        self.assertEqual(out["snoozes"], {"moved": [iid], "until": "After", "woke": []})
        it = self.item(iid)
        self.assertEqual((it["status"], it["snoozed_until"]), ("snoozed", "sprint:After"))
        # The view is left as it was.
        from pmtool import views
        self.assertEqual(views.find_view(self.conn(), "demo", "Next up")["definition"], {"sprint": "Next"})
        from pmtool import db
        ev = [e for e in db.list_events(self.conn(), "demo", limit=20) if e["kind"] == "triage_snooze"][0]
        self.assertEqual((ev["data"]["until"], ev["data"]["moved_from"]), ("sprint:After", "Next"))

    def test_text_output(self):
        self.ok(*self.P, "view", "add", "Next up", "--definition", json.dumps({"sprint": "Next"}))
        iid = self.snoozed("Flaky test")
        text = self.ok(*self.P, "sprint", "delete", "Next")
        self.assertIn("saved view 'Next up' still picks it (left as it is; the board shows the sprint as deleted)", text)
        self.assertIn("triage #%d snoozed until it starts: now until After starts" % iid, text)

    def test_woken_when_no_planned_sprint_is_left(self):
        self.ok(*self.P, "sprint", "delete", "After")
        iid = self.snoozed("Flaky test")
        out = self.j(*self.P, "sprint", "delete", "Next")
        self.assertEqual(out["snoozes"], {"moved": [], "until": None, "woke": [iid]})
        it = self.item(iid)
        self.assertEqual((it["status"], it["stored_status"], it["snoozed_until"]), ("new", "new", None))
        text_ev = [e for e in __import__("pmtool.db", fromlist=["db"]).list_events(self.conn(), "demo", limit=20)
                   if e["kind"] == "triage_reopen"][0]
        self.assertEqual(text_ev["data"]["moved_from"], "Next")

    def test_other_snoozes_untouched(self):
        iid = self.snoozed("Flaky test")
        self.ok(*self.P, "sprint", "delete", "After")
        self.assertEqual(self.item(iid)["snoozed_until"], "sprint:Next")


class TestSprintGoneBoardSource(unittest.TestCase):
    def test_wiring(self):
        self.assertIn("ui.keepMissingSprint(gone)", read("board.js"))
        self.assertIn("ui.missingSprint()", read("sprint.js"))
        self.assertIn('" (deleted)"', read("board.js"))
        self.assertIn("deletedText(label, r || {})", read("sprint-delete.js"))


def prepare_gone(conn):
    from pmtool import db, triage, views
    demo_extras(conn)
    db.add_sprint(conn, "demo", "Spare")
    db.add_sprint(conn, "demo", "Later still")
    views.add_view(conn, "demo", "Spare view", {"sprint": "Spare"})
    item = triage.add_item(conn, "demo", "Flaky test", "Seen in CI")
    with conn:  # "the next sprint" when Spare was the first planned one
        triage._set(conn, item["id"], status="snoozed", snoozed_until="sprint:Spare")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSprintGoneInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=20, prepare=prepare_gone)

    def test_delete_then_apply_the_view(self):
        b = self.b
        b.size(1440, 900)
        b.open("/?project=demo")
        b.js("(() => { const s = document.getElementById('sprint'); s.value = 's:Spare';"
             " s.dispatchEvent(new Event('change')); return 1; })()")
        b.wait("!document.getElementById('sprint-delete').hidden")
        b.js("document.querySelector('#sprint-delete [data-act=ask]').click(), 1")
        b.wait("!!document.querySelector('#sprint-delete [data-act=yes]')")
        b.js("document.querySelector('#sprint-delete [data-act=yes]').click(), 1")
        said = b.wait("(t => t.includes('Deleted') && t)(document.getElementById('announcer').textContent)")
        self.assertIn("Saved view “Spare view” still picks it.", said)
        self.assertIn("1 triage item snoozed until it started now waits for Later.", said)
        b.wait("![...document.getElementById('sprint').options].map(o => o.value).includes('s:Spare')")
        # The view: the picker and the strip say the sprint was deleted.
        b.js("document.activeElement.blur(), 1")  # focus went to the Sprint picker
        b.key("v")
        b.wait("!document.getElementById('views-pop').hidden")
        b.js("[...document.querySelectorAll('.views-item')].find(n => n.textContent.includes('Spare view')).click(), 1")
        b.wait("document.getElementById('sprint').value === 's:Spare'")
        self.assertEqual(b.js("document.getElementById('sprint').selectedOptions[0].textContent"), "Spare (deleted)")
        self.assertEqual(b.js("document.getElementById('sprint-name').textContent"), "Spare")
        self.assertEqual(b.js("document.getElementById('sprint-status').textContent"), "deleted")
        self.assertEqual(b.js("document.querySelectorAll('#board .card').length"), 0)
        self.assertFalse(b.js("document.querySelector('.views-mod') && !document.querySelector('.views-mod').hidden"))
        b.shot("s15-view-deleted-sprint")
        # Another sprint ends it; a stale link to a missing sprint still falls back.
        b.open("/?project=demo&d=sp:Nowhere")
        self.assertNotEqual(b.js("document.getElementById('sprint').value"), "s:Nowhere")


# ------------------------------------------------------------ Undo of a plan whose sprint stays

class TestUndoPlanSprintStays(_tra.CLICase):
    """The request's next line after Undo of a plan whose sprint stays."""

    def setUp(self):
        super().setUp()
        self.ok(*self.P, "sprint", "add", "Sprint 1")
        self.ok(*self.P, "sprint", "start", "Sprint 1")

    def conn(self):
        from pmtool import db
        c = db.connect()
        self.addCleanup(c.close)
        return c

    def goal_planned(self, sprint="Offline mode"):
        rid = self.add("offline", "--no-assistant")
        self.pj("request", "result", str(rid), "--data",
                json.dumps({"goal": {"title": "Offline mode", "outline": ["Cache data"]}}))
        if self.conn().execute("SELECT 1 FROM sprints WHERE name = ?", (sprint,)).fetchone() is None:
            self.ok(*self.P, "sprint", "add", sprint)
        self.ok(*self.P, "task", "add", "cache", "Do cache", "--sprint", sprint, "--label", "from-user",
                "--request", str(rid))
        self.pj("request", "close", str(rid), "--status", "planned", "--sprint", sprint)
        return rid

    def next_line(self, rid):
        return self.pj("request", "show", str(rid))["next"]

    def test_sprint_with_other_tasks(self):
        from pmtool import assistant, request_goal
        rid = self.goal_planned()
        self.ok(*self.P, "task", "add", "extra", "Extra", "--sprint", "Offline mode")
        self.assertEqual(self.next_line(rid), request_goal.NEXT_PLANNED % "sprint Offline mode")
        assistant.undo(self.conn(), "demo", rid)
        self.assertEqual(self.next_line(rid), request_goal.UNDONE_KEPT % "sprint Offline mode")
        self.assertIn("You undid the plan and its tasks were removed; sprint Offline mode stays",
                      self.next_line(rid))
        self.assertNotIn("start when the PM starts", self.next_line(rid))

    def test_existing_sprint(self):
        from pmtool import assistant, request_goal
        self.ok(*self.P, "sprint", "add", "Later")
        rid = self.goal_planned(sprint="Later")
        assistant.undo(self.conn(), "demo", rid)
        self.assertEqual(self.next_line(rid), request_goal.UNDONE_KEPT % "sprint Later")

    def test_planned_again_after_undo(self):
        from pmtool import assistant, request_goal
        self.ok(*self.P, "sprint", "add", "Later")
        rid = self.goal_planned(sprint="Later")
        assistant.undo(self.conn(), "demo", rid)
        self.ok(*self.P, "task", "add", "cache2", "Cache again", "--sprint", "Later")
        self.pj("request", "close", str(rid), "--status", "planned", "--sprint", "Later", "--task", "cache2")
        self.assertEqual(self.next_line(rid), request_goal.NEXT_PLANNED % "sprint Later")


if __name__ == "__main__":
    unittest.main()
