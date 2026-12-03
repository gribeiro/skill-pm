"""QA of Sprint 19 on the board in a real browser (qa-s19-board).
Headless Chrome, real key, mouse and touch events
(conv-chrome-real-key-events), our own board server on a temp HOME,
PM_HOME, PM_DB (PM_SECRETS=file, PM_INSIGHTS_AUTO=0) and a free port,
worst-case data (scripts/qa/s19_board_lib.py: long names, three-digit
counts, every Needs you kind), 390 / 1024 / 1440 px, light and dark.

Re-tested against their done definitions:

- rename-to-skillpm: the tab title and the header's name on every view,
  the wordmark whole where it shows, no "ServicePM" in the page.
- needs-you-simple-ask (board side): every kind answered in the strip
  with keys or the mouse at every width and mode, the state each answer
  leaves the task in, Undo, the header count, a poll while choosing.
- squad-msg-board and squad-wake-never-silent: writing, a lead reply by
  poll, the lead's question answered in the thread, unread marks; "Can't
  be reached" with the reason (a removed folder, a wake that dies).
- squads-list-board-on-top, qa-bug-plugin-board-panel-shows-on-squads:
  exactly one of the board and the Squads list after every way of going
  between them, also with the board's timers 15x faster.
- qa-bug-plugin-render-hook-waits-for-next-render (fleet project).
- qa-bug-nav-later-link-stays-after-one-gives-way and the header rule on
  every view (HeaderRule).
- qa-bug-phone-sprint-name-cut-mid-word, qa-bug-ellipsis-cuts-words-in-
  update-and-triage, qa-bug-phone-show-requests-command-does-nothing,
  qa-bug-phone-filters-taller-than-screen.
- readme-screenshots and the three docs bugs (DocsVsBoard, no browser).
- New: squad archive on the board (archive with Undo, the warning,
  hidden by default, Show archived, restore, history kept) and the
  Roadmap's move and run order (keys, drag, menu, warning, Undo, the
  sprint picker after a move, the phone's buttons).
- Keyboard and names on the new surfaces: Tab reaches every control with a
  visible ring, every control has a name.

Open bugs are expectedFailure tests named after the bug's slug.

    python3 scripts/qa/s19_board_lib.py tests [--shots DIR]
    PM_BROWSER_TESTS=1 python3 -m unittest tests.qa.test_board_s19

Screenshots and s19-results.json go to <tmp>/pm-qa-s19-board/shots unless
QA_SHOTS_DIR is set; the committed ones are in docs/qa/shots/s19/.
Report: docs/qa/sprint-19/board.md.
"""

import json
import os
import pathlib
import re
import sys
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "qa"))
sys.path.insert(0, str(ROOT / "scripts"))

import board_pages_qa as qa  # noqa: E402
import s19_board_lib as lib  # noqa: E402

s18 = lib.s18
bs = qa.bs
BROWSER = os.environ.get("PM_BROWSER_TESTS") == "1"
H = None
OUT = {"rows": [], "notes": []}
SHOT_BUDGET = [24]
P = lib.P


def start():
    global H
    if H is None:
        if bs.find_chrome() is None:
            raise unittest.SkipTest(bs.chrome_missing_message())
        h = lib.Harness()
        h.__enter__()
        H = h
    return H


def save():
    where = os.environ.get("QA_RESULTS_DIR")
    path = pathlib.Path(where) if where else (H.out if H is not None else lib.shots_dir())
    path.mkdir(parents=True, exist_ok=True)
    path = path / "s19-results.json"
    try:
        old = json.loads(path.read_text())
    except (OSError, ValueError):
        old = {}
    done = {(r["task"], r["width"], r["mode"], r["check"]) for r in OUT["rows"]}
    old["rows"] = [r for r in old.get("rows", []) if (r["task"], r["width"], r["mode"], r["check"]) not in done] \
        + OUT["rows"]
    old["notes"] = OUT["notes"]
    path.write_text(json.dumps(old, indent=1))


def tearDownModule():
    global H
    if H is not None:
        try:
            save()
        finally:
            for note in H.notes:
                print("note:", note, file=sys.stderr)
            H.close()
            H = None


def progress(msg):
    if os.environ.get("QA_PROGRESS"):
        print("  [s19] " + msg, file=sys.stderr, flush=True)


def shot(name):
    p = H.shot_small(name)
    return p.name if p else None


def fail_shot(name):
    if SHOT_BUDGET[0] <= 0:
        return None
    SHOT_BUDGET[0] -= 1
    return shot("fail-" + name)


def rec(task, width, mode, check, ok, evidence="", shot_name=None):
    """One row of the report; a failure gets a screenshot (budgeted)."""
    if not ok and shot_name is None and H is not None and width != "-":
        shot_name = fail_shot(re.sub(r"[^a-z0-9]+", "-", "%s-%s-%s-%s" % (task, check, width, mode)).strip("-")[:80])
    OUT["rows"].append({"task": task, "width": width, "mode": mode, "check": check, "ok": bool(ok),
                        "evidence": str(evidence)[:300], "shot": shot_name})
    return ok


def bad(task, check=None):
    return ["%s %s %s: %s" % (r["width"], r["mode"], r["check"], r["evidence"]) for r in OUT["rows"]
            if r["task"] == task and not r["ok"] and (check is None or r["check"] == check)]


def size(wname, mode):
    H.close_dialogs()
    H.size_name(wname, mode)


def conn():
    return H.conn()


def overflow():
    return H.js("document.documentElement.scrollWidth > document.documentElement.clientWidth + 1")


class Base(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        start()


def page_errors():
    return [e for e in H.errors() if "favicon" not in e[1] and "net::ERR" not in e[1]
            and not s18_caps(e[1])]


def s18_caps(line):
    return bool(re.search(r"status of 40[45]\b.*/api/insights/[^/\s]+/0/react\b", line))


# ---------------------------------------------------------------- rename

@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class Rename(Base):
    """rename-to-skillpm: the tab title and the header say SkillPM on every
    view; the wordmark shows whole where the header rule shows it (1440
    and up with a mouse) and the home link keeps the name everywhere."""

    T = "rename-to-skillpm"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.res = {}
        for wname in lib.WIDTHS:
            for mode in lib.MODES:
                size(wname, mode)
                for view, path, ready in s18.VIEWS:
                    path = path.replace("{squad}", "web")
                    try:
                        H.nav(path, P, ready, quick=True)
                        time.sleep(0.4)
                    except Exception as e:  # noqa: BLE001
                        cls.res[(wname, mode, view)] = {"error": str(e)[:160]}
                        continue
                    b = H.js(lib.BRAND_JS)
                    names = [n for r, w, n in s18.ax_names(H, "header.top h1")["named"] if r == "link"]
                    b["axname"] = names[0] if names else None
                    cls.res[(wname, mode, view)] = b
                    if view == "board" and mode == "light":
                        b["shot"] = shot("brand-%s-%s" % (wname, mode))
        save()

    def test_tab_title_and_no_old_name_on_every_view(self):
        for (wname, mode, view), b in sorted(self.res.items()):
            ok = "error" not in b and "SkillPM" in b["title"] and "ServicePM" not in b["title"] and not b["body"]
            rec(self.T, wname, mode, "title " + view, ok, b.get("error") or "%r, ServicePM in page: %s" % (
                b.get("title"), b.get("body")))
        self.assertEqual(bad(self.T, None) and [x for x in bad(self.T) if " title " in x], [])

    def test_home_link_named_skillpm(self):
        for (wname, mode, view), b in sorted(self.res.items()):
            if "error" in b:
                continue
            ok = (b["axname"] or "").strip() == "SkillPM"
            rec(self.T, wname, mode, "home link name " + view, ok, "accessible name %r" % b["axname"])
        self.assertEqual([x for x in bad(self.T) if "home link" in x], [])

    def test_wordmark_whole_where_it_shows(self):
        out = []
        for (wname, mode, view), b in sorted(self.res.items()):
            if "error" in b:
                continue
            if wname == "1440":
                ok = b["shown"] and b["text"] == "SkillPM" and not b["overflow"] and not b["clippedBy"]
                rec(self.T, wname, mode, "wordmark " + view, ok, "shown %s, text %r, rect %r, clipped by %s" % (
                    b["shown"], b["text"], b["rect"], b["clippedBy"]), b.get("shot"))
                if not ok:
                    out.append((wname, mode, view, b))
            # Below 1440 the wordmark goes by design (direction.md, Header;
            # on a phone the mark too): its name stays (test_home_link_named).
        self.assertEqual(out, [])


# ---------------------------------------------------------------- Needs you

NEEDS = {}
KINDS = ("review", "done?", "blocked", "yours", "ask", "escalation", "squad", "request")


def needs_load(wname, mode):
    size(wname, mode)
    H.nav("/", P, "!!document.querySelector('#board .card')", quick=True)
    H.js("sessionStorage.setItem('pm-needs-expanded', '1'), 1")
    H.nav("/", P, "document.querySelectorAll('#needs-list .needs-row').length > 0", quick=True)
    time.sleep(0.5)


def needs_count_ok():
    st = H.js(lib.NEEDS_STATE_JS)
    return st["count"] == str(st["rows"]), st


def choice(key, n):
    return "%s ~ .needs-line .needs-choice:nth-child(%d)" % (lib.row_sel(key), n)


def gone(key, timeout=8):
    H.wait("!document.querySelector(%s)" % json.dumps(lib.row_sel(key)), timeout, what="row %s gone" % key)


def answer_kind(kind, key, keys_first):
    """Answer one item; returns (ok, evidence). ``keys_first``: real keys,
    else the mouse."""
    from pmtool import assistant, db, squad_messages as sm, squad_reach
    sel = lib.row_sel(key)
    H.wait("!!document.querySelector(%s)" % json.dumps(sel), 10, what="row " + key)
    c = conn()
    try:
        if kind == "review":
            lib.focus(H, sel)
            lib.digit(H, 1)
            H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
            said = H.js("(document.querySelector('.is-open .needs-said') || {}).textContent")
            lib.enter(H)
            gone(key)
            t = db.get_task(c, P, key)
            ok = (t["status"], t["owner"]) == ("review", "pm") and said == "The PM merges it."
            return ok, "said %r, then %s/%s" % (said, t["status"], t["owner"])
        if kind == "done?":
            H.click(choice(key, 1))
            H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
            if keys_first:
                lib.enter(H)
            else:
                H.click(".is-open .needs-send")
            gone(key)
            t = db.get_task(c, P, key)
            return t["status"] == "done", "Yes, close it: %s/%s" % (t["status"], t["owner"])
        if kind == "blocked":
            if keys_first:
                lib.focus(H, sel)
                lib.digit(H, 1)
            else:
                H.click(choice(key, 1))
            H.wait("document.activeElement.classList.contains('ask-other')", what="answer box focused")
            lib.typed(H, "Violet")
            if keys_first:
                lib.enter(H)
            else:
                H.click(".is-open .needs-send")
            gone(key)
            t = db.get_task(c, P, key)
            ok = (t["status"], t["owner"]) == ("backlog", "pm") and "Your answer: Violet" in (t["notes"] or "")
            return ok, "%s/%s, notes %r" % (t["status"], t["owner"], (t["notes"] or "")[-60:])
        if kind == "yours":
            if keys_first:
                lib.focus(H, sel)
                lib.enter(H)
                H.wait("document.activeElement.type === 'radio'", what="radio focused")
                lib.digit(H, 3)
                lib.enter(H)
            else:
                H.click(choice(key, 3))
                H.click(".is-open .needs-send")
            gone(key)
            t = db.get_task(c, P, key)
            return t["owner"] == "you" and t["status"] != "done", "Keep it: %s/%s" % (t["status"], t["owner"])
        if kind == "ask":
            if keys_first:
                lib.focus(H, sel)
                lib.digit(H, 2)
                H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
                lib.enter(H)
            else:
                H.click(choice(key, 2))
                H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
                H.click(".is-open .needs-send")
            gone(key)
            t = db.get_task(c, P, key)
            ok = "Cards or a list for the inbox?”: List" in (t["notes"] or "")
            return ok, "%s/%s, notes %r" % (t["status"], t["owner"], (t["notes"] or "")[-70:])
        if kind == "escalation":
            if keys_first:
                lib.focus(H, sel)
                lib.digit(H, 2)
                H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
                lib.enter(H)
            else:
                H.click(choice(key, 2))
                H.click(".is-open .needs-send")
            gone(key)
            t = db.get_task(c, P, key)
            return t["owner"] == "pm", "Hand it back: %s/%s" % (t["status"], t["owner"])
        if kind == "squad":
            with mock.patch.object(squad_reach, "kick", return_value="none"):
                if keys_first:
                    lib.focus(H, sel)
                    lib.digit(H, 1)
                    H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
                    lib.enter(H)
                else:
                    H.click(choice(key, 2))
                    H.click(".is-open .needs-send")
                gone(key)
            v = sm.view(c, P, "web")
            want = "Keep" if keys_first else "Drop"
            got = v["messages"][-1]["data"]["answers"][0]["selected"] if v["messages"][-1]["kind"] == "answer" else None
            return v["question"] is None and got == [want], "thread answer %r, question left %r" % (
                got, bool(v["question"]))

        if kind == "request":
            rid = int(key.split(":")[1])

            def started(cn, project, r, *a, **k):
                # As a resumed run does (tests/test_needs_ask_board.py's
                # stand-in): the request is the assistant's again, not
                # waiting on you. Committed, or the next poll reads the
                # request as still waiting (no run is live: the mock
                # started none) and the row comes back.
                cn.execute("UPDATE requests SET status = 'new' WHERE id = ?", (r,))
                cn.commit()
            with mock.patch.object(assistant, "_resume", side_effect=started) as resume:
                if keys_first:
                    lib.focus(H, sel)
                    lib.digit(H, 1)
                    H.wait("document.activeElement.classList.contains('needs-send')", what="Send focused")
                    lib.enter(H)
                else:
                    H.click(choice(key, 1))
                    H.click(".is-open .needs-send")
                gone(key)
            return resume.called, "request #%d answered, assistant resumed: %s" % (rid, resume.called)
        return False, "unknown kind"
    finally:
        c.close()


def run_needs():
    if NEEDS:
        return NEEDS
    res = {k: [] for k in KINDS + ("count", "undo", "poll")}
    for i, wname in enumerate(lib.WIDTHS):
        for j, mode in enumerate(lib.MODES):
            c = conn()
            keys = lib.make_needs(c, "%s%s" % (wname, mode[0]))
            c.close()
            needs_load(wname, mode)
            ok, st = needs_count_ok()
            res["count"].append(rec("needs-you-simple-ask", wname, mode, "header count = rows", ok,
                                    {k: v for k, v in st.items() if k != "keys"}))
            keys_first = (i + j) % 2 == 0
            for kind in KINDS:
                try:
                    before = H.js(lib.NEEDS_STATE_JS)
                    ok, ev = answer_kind(kind, keys[kind], keys_first)
                    time.sleep(0.4)
                    cnt_ok, st = needs_count_ok()
                    ok_n = cnt_ok and int(st["count"]) == int(before["count"]) - 1
                    ev += "; count %s -> %s" % (before["count"], st["count"])
                    came = sorted(set(st["keys"]) - set(before["keys"]))
                    if came:
                        ev += "; rows that came meanwhile: %s" % came
                    ok = ok and ok_n
                except Exception as e:  # noqa: BLE001
                    ok, ev = False, "error: %s" % str(e)[:200]
                res[kind].append(rec("needs-you-simple-ask", wname, mode, "answer %s (%s)" % (
                    kind, "keys" if keys_first else "mouse"), ok, ev))
                if kind == "review" and ok:
                    # Undo, by mouse; the item comes back to you.
                    try:
                        H.click('.needs-sent-row[data-key="task:%s"] .needs-undo' % keys[kind])
                        H.wait("!!document.querySelector(%s)" % json.dumps(lib.row_sel(keys[kind])), 8,
                               what="row back after Undo")
                        c = conn()
                        from pmtool import db
                        t = db.get_task(c, P, keys[kind])
                        c.close()
                        u_ok = t["owner"] == "you"
                        ev = "after Undo %s/%s" % (t["status"], t["owner"])
                    except Exception as e:  # noqa: BLE001
                        u_ok, ev = False, "error: %s" % str(e)[:200]
                    res["undo"].append(rec("needs-you-simple-ask", wname, mode, "undo", u_ok, ev))
            if mode == "light":
                # One look at the open form per width.
                try:
                    c = conn()
                    k2 = lib.make_needs(c, "%sshot" % wname)
                    c.close()
                    needs_load(wname, mode)
                    lib.focus(H, lib.row_sel(k2["review"]))
                    lib.digit(H, 1)
                    time.sleep(0.4)
                    H.js("document.querySelector('.is-open').scrollIntoView({block: 'center'}), 1")
                    rec("needs-you-simple-ask", wname, mode, "open form drawn", not overflow(),
                        "no horizontal overflow with the form open", shot("needs-open-%s" % wname))
                    lib.escape(H)
                except Exception as e:  # noqa: BLE001
                    rec("needs-you-simple-ask", wname, mode, "open form drawn", False, str(e)[:200])
            progress("needs %s %s" % (wname, mode))
    # A poll while choosing: typed text and focus survive.
    for wname, mode in (("1024", "light"), ("390", "dark")):
        try:
            c = conn()
            k = lib.make_needs(c, "poll%s" % wname)
            c.close()
            needs_load(wname, mode)
            lib.focus(H, lib.row_sel(k["blocked"]))
            lib.digit(H, 1)
            H.wait("document.activeElement.classList.contains('ask-other')", what="answer box")
            lib.typed(H, "Violet, but")
            c = conn()
            from pmtool import db
            db.add_task(c, P, "poll-new-" + wname, "Arrived while you chose " + wname, priority="P2",
                        sprint=db.active_sprint(c, P)["name"])
            c.close()
            H.wait("document.getElementById('board').innerText.indexOf('Arrived while you chose %s') >= 0" % wname,
                   20, what="the poll")
            time.sleep(0.5)
            kept = H.js("document.activeElement.classList.contains('ask-other')")
            lib.typed(H, " darker")
            val = H.js("document.activeElement.value")
            ok = kept and val == "Violet, but darker"
            res["poll"].append(rec("needs-you-simple-ask", wname, mode, "poll while choosing", ok,
                                   "focus kept %s, value %r" % (kept, val)))
            lib.escape(H)
        except Exception as e:  # noqa: BLE001
            res["poll"].append(rec("needs-you-simple-ask", wname, mode, "poll while choosing", False, str(e)[:200]))
    NEEDS.update(res)
    save()
    return NEEDS


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class NeedsYou(Base):
    """needs-you-simple-ask, board side: each kind answered in the strip at
    390 / 1024 / 1440, light and dark (keys and mouse in turn), on demo's
    worst-case list (20+ items, the Show all list)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run_needs()

    LABEL = {"count": "header count", "undo": " undo:", "poll": "poll while choosing"}

    def check(self, kind):
        rows = NEEDS[kind]
        label = self.LABEL.get(kind, "answer %s (" % kind)
        msgs = [x for x in bad("needs-you-simple-ask") if label in x]
        self.assertEqual(len(rows), 2 if kind == "poll" else 6, msgs)
        self.assertTrue(all(rows), msgs)

    def test_review_merge_it(self):
        self.check("review")

    def test_review_without_branch_close_it(self):
        self.check("done?")

    def test_blocked_answer_in_words(self):
        self.check("blocked")

    def test_yours_keep_it(self):
        self.check("yours")

    def test_structured_ask(self):
        self.check("ask")

    def test_squad_escalation(self):
        self.check("escalation")

    def test_lead_question(self):
        self.check("squad")

    def test_request_question(self):
        self.check("request")

    def test_header_count_follows(self):
        self.check("count")

    def test_undo(self):
        self.check("undo")

    def test_poll_while_choosing(self):
        self.check("poll")


# ---------------------------------------------------------------- squad thread

def open_thread(name):
    H.nav("/squads", P, "!!document.querySelector('.squad-card[data-squad=\"%s\"] .sq-card-btn')" % name)
    H.click('.squad-card[data-squad="%s"] .sq-card-btn' % name)
    H.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg[data-id]')",
           what="squad thread")
    time.sleep(0.5)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadThread(Base):
    """squad-msg-board at 390 / 1024 / 1440, light and dark: an unread
    mark on the card, the lead's question answered in the thread with a
    digit, writing with real keys (Ctrl+Enter), a lead reply by poll."""

    T = "squad-msg-board"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from pmtool import squad_messages as sm, squad_reach
        cls.res = {"unread": [], "answer": [], "write": [], "reply": [], "cleared": []}
        for wname in lib.WIDTHS:
            for mode in lib.MODES:
                size(wname, mode)
                tag = "%s %s" % (wname, mode)
                c = conn()
                sm.say(c, P, "web", "A note from the lead at %s." % tag, by=sm.LEAD)
                if sm.view(c, P, "web")["question"] is None:
                    sm.ask(c, P, "web", s18.QUESTION)
                c.close()
                try:
                    H.nav("/squads", P, "!!document.querySelector('.squad-card[data-squad=\"web\"] .sq-card-btn')")
                    txt = H.js("document.querySelector('.squad-card[data-squad=\"web\"] .sq-card-btn').innerText"
                               ".replace(/\\s+/g, ' ').trim()")
                    # Squads rows (6c54df3, changes/squads-list-rows.md): the
                    # lead's question is the row's state ("The lead asks: ..."),
                    # unread stays on Messages, which no longer says
                    # "Question for you" (updated by qa-s19-land-what-is-done).
                    row = H.js("document.querySelector('.squad-card[data-squad=\"web\"]').innerText"
                               ".replace(/\\s+/g, ' ').trim()")
                    cls.res["unread"].append(rec(cls.T, wname, mode, "unread mark on the card",
                                                 bool(re.search(r"\d+ new", txt)) and "The lead asks" in row,
                                                 "%s | row: %s" % (txt, row[:160])))
                    open_thread("web")
                    H.wait("document.activeElement.name === 'sq-q0'", what="focus on the question")
                    lib.digit(H, 2)
                    H.wait("!!document.querySelector('input[name=sq-q0]:checked')", what="a choice")
                    picked = H.js("document.querySelector('input[name=sq-q0]:checked').value")
                    with mock.patch.object(squad_reach, "kick", return_value="none"):
                        H.click("#sq-answer")
                        time.sleep(0.8)
                    c = conn()
                    v = sm.view(c, P, "web")
                    c.close()
                    got = v["messages"][-1]["data"]["answers"][0]["selected"] if v["messages"][-1]["kind"] == "answer" else None
                    cls.res["answer"].append(rec(cls.T, wname, mode, "answer the lead's question in the thread",
                                                 v["question"] is None and got == [picked],
                                                 "picked %r with 2, stored %r" % (picked, got)))
                    lib.focus(H, "#sq-say")
                    lib.typed(H, "Please keep the footer links (%s)." % tag)
                    with mock.patch.object(squad_reach, "kick", return_value="none"):
                        lib.enter(H, mods=2)
                        H.wait("document.getElementById('sq-say').value === ''", what="box emptied")
                    c = conn()
                    last = sm.view(c, P, "web")["messages"][-1]
                    cls.res["write"].append(rec(cls.T, wname, mode, "write with Ctrl+Enter",
                                                (last["author"], last["body"]) == ("you", "Please keep the footer links (%s)." % tag),
                                                "%s: %r" % (last["author"], last["body"])))
                    sm.mark_read(c, P, "web", sm.LEAD)
                    sm.say(c, P, "web", "Footer links stay (%s)." % tag, by=sm.LEAD)
                    c.close()
                    try:
                        H.wait("document.getElementById('sq-thread').innerText.indexOf('Footer links stay (%s).') >= 0"
                               % tag, 15, what="the lead's reply")
                        ok = True
                    except qa.QAError:
                        ok = False
                    sh = shot("thread-%s" % wname) if mode == "light" else None
                    cls.res["reply"].append(rec(cls.T, wname, mode, "lead reply arrives by poll",
                                                ok and not overflow(), "reply shown %s, overflow %s" % (ok, overflow()),
                                                sh))
                    lib.escape(H)
                    H.wait("!document.getElementById('sq-thread').open", what="thread closed")
                    t0 = time.monotonic()
                    card_js = ("document.querySelector('.squad-card[data-squad=\"web\"] .sq-card-btn').innerText"
                               ".replace(/\\s+/g, ' ').trim()")
                    txt = H.js(card_js)
                    while "new" in txt and time.monotonic() - t0 < 5:
                        time.sleep(0.25)
                        txt = H.js(card_js)
                    c = conn()
                    v = sm.view(c, P, "web")
                    c.close()
                    cls.res["cleared"].append(rec(cls.T, wname, mode, "unread mark gone after reading",
                                                  "new" not in txt, "%r after %.1f s; your read mark %s of %s" % (
                                                      txt, time.monotonic() - t0, v["reads"]["you"], v["last_id"])))
                except Exception as e:  # noqa: BLE001
                    rec(cls.T, wname, mode, "thread flow", False, "error: %s" % str(e)[:200])
                progress("thread %s" % tag)
        # The stale count is a race (about half the time on a quiet
        # machine): four more tries at 1440 make a pass by luck unlikely.
        size("1440", "light")
        for n in range(4):
            try:
                cls.res["cleared"].append(cls.reply_while_open("again %d" % n))
            except Exception as e:  # noqa: BLE001
                cls.res["cleared"].append(rec(cls.T, "1440", "light", "unread mark gone after reading (again %d)" % n,
                                              False, "error: %s" % str(e)[:200]))
        save()

    @classmethod
    def reply_while_open(cls, tag):
        """Write, a lead reply arrives by poll while the thread is open,
        close: the card's count must not say the reply is new (your read
        mark has it)."""
        from pmtool import squad_messages as sm, squad_reach
        open_thread("web")
        lib.focus(H, "#sq-say")
        lib.typed(H, "Please (%s)." % tag)
        with mock.patch.object(squad_reach, "kick", return_value="none"):
            lib.enter(H, mods=2)
            H.wait("document.getElementById('sq-say').value === ''", what="box emptied")
        c = conn()
        sm.mark_read(c, P, "web", sm.LEAD)
        sm.say(c, P, "web", "Reply (%s)." % tag, by=sm.LEAD)
        c.close()
        H.wait("document.getElementById('sq-thread').innerText.indexOf('Reply (%s).') >= 0" % tag, 15, what="reply")
        lib.escape(H)
        H.wait("!document.getElementById('sq-thread').open", what="thread closed")
        card_js = "document.querySelector('.squad-card[data-squad=\"web\"] .sq-card-btn').innerText.replace(/\\s+/g, ' ').trim()"
        t0 = time.monotonic()
        txt = H.js(card_js)
        while "new" in txt and time.monotonic() - t0 < 5:
            time.sleep(0.25)
            txt = H.js(card_js)
        c = conn()
        v = sm.view(c, P, "web")
        c.close()
        return rec(cls.T, "1440", "light", "unread mark gone after reading (%s)" % tag, "new" not in txt,
                   "%r after %.1f s; your read mark %s of %s" % (txt, time.monotonic() - t0, v["reads"]["you"],
                                                                v["last_id"]))

    def all_ok(self, k):
        self.assertGreaterEqual(len(self.res[k]), 6, bad(self.T))
        self.assertTrue(all(self.res[k]), bad(self.T))

    def test_unread_mark_on_card(self):
        self.all_ok("unread")

    def test_answer_question_in_thread(self):
        self.all_ok("answer")

    def test_write_with_real_keys(self):
        self.all_ok("write")

    def test_lead_reply_by_poll(self):
        self.all_ok("reply")

    def test_bug_squad_card_unread_stays_after_reading(self):
        """qa-bug-squad-card-unread-stays-after-reading (fixed on main
        2026-11-30; mark removed by qa-remove-expected-failure-marks): a
        lead reply read in the open thread still shows as "1 new" on the
        card (40 s and more, until a reload), in about half the tries."""
        self.all_ok("cleared")


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class WakeNeverSilent(Base):
    """squad-wake-never-silent: "Can't be reached" with the reason, for a
    removed folder and for a wake that dies at startup (a pm whose package
    fails to import; never a claude)."""

    T = "squad-wake-never-silent"

    def launched(self, name):
        import uuid
        from pmtool import squads
        c = conn()
        squads.update_squad(c, P, name, lead_session=str(uuid.uuid4()), lead_pid=4242, status="stopped")
        c.close()

        def back():
            c2 = conn()
            squads.update_squad(c2, P, name, lead_session=None, lead_pid=None, status="idle")
            c2.close()
        self.addCleanup(back)

    def send(self, name, text):
        H.nav("/squad/" + name, P, "!document.getElementById('crumb').hidden")
        H.click(".sq-crumb-btn")
        H.wait("document.getElementById('sq-thread').open && !!document.getElementById('sq-say')", what="thread")
        time.sleep(0.6)
        lib.focus(H, "#sq-say")
        lib.typed(H, text)
        lib.enter(H, mods=2)

    def unreachable(self, wname, mode, case, needle):
        try:
            H.wait("document.getElementById('sq-lead').innerText.indexOf(\"Can't be reached\") >= 0", 40,
                   what="Can't be reached")
            H.wait("!!document.querySelector('.sq-notice[data-kind=\"wake_failed\"]')", 8, what="notice")
            notes = H.js("[...document.querySelectorAll('.sq-notice[data-kind=\"wake_failed\"] .sq-notice-text')]"
                         ".map(n => n.textContent)")
            ok = len(notes) >= 1 and needle in notes[-1]
            ev = "notice: %r" % (notes[-1][:200] if notes else None)
        except qa.QAError as e:
            ok, ev = False, "%s; lead line %r" % (e, H.js("document.getElementById('sq-lead').innerText")[:160])
        sh = shot("wake-%s-%s" % (case, wname)) if ok and mode == "light" else None
        rec(self.T, wname, mode, "Can't be reached: " + case, ok, ev, sh)
        lib.escape(H)
        return ok

    def test_removed_folder(self):
        from pmtool import squad_reach, squad_runtime
        results = []
        for wname, mode in (("1440", "light"), ("390", "dark")):
            size(wname, mode)
            self.launched("core")
            gone_dir = os.path.join(str(H.tmp), "removed-worktree-" + wname)
            squad_runtime.write_state(P, "core", {"cwd": gone_dir})
            self.addCleanup(squad_runtime.write_state, P, "core", {})
            with mock.patch.object(squad_reach, "WAKE_GRACE_S", 1.0):
                self.send("core", "Is anyone there (%s)?" % wname)
                results.append(self.unreachable(wname, mode, "removed folder", "is gone"))
        self.assertTrue(all(results), bad(self.T))

    def test_wake_dies_at_startup(self):
        from pmtool import squad_reach, squad_runtime
        import subprocess
        root = os.path.join(str(H.tmp), "half")
        os.makedirs(os.path.join(root, "bin"), exist_ok=True)
        os.makedirs(os.path.join(root, "pmtool"), exist_ok=True)
        with open(squad_reach.BIN_PM) as f, open(os.path.join(root, "bin", "pm"), "w") as out:
            out.write(f.read())
        pathlib.Path(root, "pmtool", "__init__.py").write_text("")
        pathlib.Path(root, "pmtool", "cli.py").write_text("raise ImportError('QA: half-updated checkout')\n")
        repo = os.path.join(str(H.tmp), "docs-repo")
        os.makedirs(repo, exist_ok=True)
        subprocess.run(["git", "init", "-q", repo], check=True)
        subprocess.run(["git", "-C", repo, "-c", "user.email=qa@example.invalid", "-c", "user.name=QA", "commit",
                        "-q", "--allow-empty", "-m", "init"], check=True)
        subprocess.run(["git", "-C", repo, "config", "pm.project", P], check=True)
        size("1024", "light")
        self.launched("docs")
        squad_runtime.write_state(P, "docs", {"cwd": repo})
        self.addCleanup(squad_runtime.write_state, P, "docs", {})
        with mock.patch.object(squad_reach, "BIN_PM", os.path.join(root, "bin", "pm")), \
                mock.patch.object(squad_reach, "WAKE_GRACE_S", 1.0):
            self.send("docs", "Wake up, please.")
            ok = self.unreachable("1024", "light", "wake dies at startup", "stopped before it reported")
        self.assertTrue(ok, bad(self.T))


# ---------------------------------------------------------------- board vs Squads

def one_view(task, wname, mode, step):
    time.sleep(0.5)
    v = lib.views_shown(H)
    if v["path"] == "/squads":
        ok = v["squads"] and not v["board"] and not v["needs"] and not v["strip"]
    else:
        ok = v["board"] and not v["squads"]
    return rec(task, wname, mode, "one view after " + step, ok, v)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class BoardVsSquads(Base):
    """squads-list-board-on-top: exactly one of the board and the Squads
    list shows after each way of going between /, /squads and /squad/web;
    qa-bug-plugin-board-panel-shows-on-squads: on /squads only the list
    shows in main .wrap, watched through about 45 s of the board's timers
    (run 15x faster)."""

    T = "squads-list-board-on-top"

    def sequence(self, wname, mode):
        T = self.T
        H.nav("/", P, "!!document.querySelector('#board .card')")
        results = []
        H.click("#nav-squads")
        results.append(one_view(T, wname, mode, "Squads link"))
        H.click("#nav-board")
        results.append(one_view(T, wname, mode, "Board link"))
        lib.cmdk_run(H, "Go to Squads")
        results.append(one_view(T, wname, mode, "command Go to Squads"))
        lib.cmdk_run(H, "Go to Board")
        results.append(one_view(T, wname, mode, "command Go to Board"))
        H.js("history.back(), 1")
        results.append(one_view(T, wname, mode, "Back"))
        H.js("history.forward(), 1")
        results.append(one_view(T, wname, mode, "Forward"))
        H.click("#nav-squads")
        # Squads rows (6c54df3, changes/squads-list-rows.md): the row has no
        # "Open board" button any more; the squad's name is the link to its
        # board (static/squads.js make(): routeLink(name, routeUrl("board"))).
        H.wait("!!document.querySelector('.squad-card[data-squad=\"web\"] .sq-name a')",
               what="the name link on web's row")
        H.click('.squad-card[data-squad="web"] .sq-name a')
        results.append(one_view(T, wname, mode, "a squad's board from its card"))
        H.js("history.back(), 1")
        results.append(one_view(T, wname, mode, "Back from a squad's board"))
        # Quickly, with polls in flight: six clicks without waiting.
        for i in range(6):
            H.js("document.getElementById('%s').click(), 1" % ("nav-board" if i % 2 == 0 else "nav-squads"))
            time.sleep(0.05)
        results.append(one_view(T, wname, mode, "six quick switches"))
        # Right after a card drag.
        H.click("#nav-board")
        time.sleep(0.6)
        if not H.mobile:
            card = H.js("(() => { const c = [...document.querySelectorAll('#board .card')].find(n => "
                        "n.getBoundingClientRect().top > 100 && n.getBoundingClientRect().bottom < innerHeight);"
                        " return c ? 'article.card[data-id=\"' + c.dataset.id + '\"]' : null; })()")
            if card:
                x, y = H.center(card)
                H.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1)
                for k in range(1, 6):
                    H.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x + 12 * k, y=y + 6 * k,
                               button="left", buttons=1)
                H.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x + 60, y=y + 30, button="left",
                           clickCount=1)
                H.js("document.getElementById('nav-squads').click(), 1")
                results.append(one_view(T, wname, mode, "right after a card drag"))
        return results

    def test_one_view_after_every_way(self):
        out = []
        for wname, mode in (("1440", "light"), ("1024", "dark"), ("390", "light")):
            size(wname, mode)
            try:
                out += self.sequence(wname, mode)
            except Exception as e:  # noqa: BLE001
                out.append(rec(self.T, wname, mode, "sequence", False, "error: %s" % str(e)[:200]))
        self.assertTrue(out and all(out), bad(self.T))

    def test_squads_alone_with_fast_timers(self):
        """Also qa-bug-plugin-board-panel-shows-on-squads."""
        T2 = "qa-bug-plugin-board-panel-shows-on-squads"
        size("1440", "light")
        seen, views = set(), []
        with lib.fast_timers(H):
            H.nav("/squads", P, "!!document.querySelector('.squad-card')")
            end = time.monotonic() + 4
            while time.monotonic() < end:
                v = lib.views_shown(H)
                seen.update(v["kids"])
                views.append(v["board"])
                time.sleep(0.2)
            H.nav("/", P, "!!document.querySelector('#board .card')")
        kids = sorted(seen)
        rec(T2, "1440", "light", "only the Squads list in main .wrap (~45 s of polls)", kids == ["squads-view"], kids)
        rec(self.T, "1440", "light", "board never drawn on /squads (~45 s of polls)", not any(views),
            "%d samples, board drawn in %d" % (len(views), sum(views)))
        self.assertEqual(kids, ["squads-view"])
        self.assertFalse(any(views))


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class PluginRenderHook(Base):
    """qa-bug-plugin-render-hook-waits-for-next-render: a render hook a
    plugin registers after the board's first render runs for the board
    already drawn (fleet project, qa-panels off then on)."""

    T = "qa-bug-plugin-render-hook-waits-for-next-render"
    PARTS = ("({panel: !!document.querySelector('.qa-main-panel'),"
             " button: !!document.getElementById('qa-head-btn')})")

    def tearDown(self):
        H.api("PUT", "/api/plugins/qa-panels", {"enabled": True})

    def test_hook_runs_for_the_board_drawn(self):
        import s13_board_lib as s13
        out = []
        for wname, mode in (("1440", "light"), ("1024", "dark")):
            H.api("PUT", "/api/plugins/qa-panels", {"enabled": False})
            size(wname, mode)
            H.nav("/", s13.FLEET, "!!document.querySelector('#board .card')")
            time.sleep(1.0)
            off = H.js(self.PARTS)
            H.api("PUT", "/api/plugins/qa-panels", {"enabled": True})
            H.js("import('/plugins.js').then(m => m.loadPlugins()), 1")
            try:
                H.wait("[...document.querySelectorAll('#board .card *')].some(n => n.textContent.trim() === 'qa-field')",
                       15, what="the plugin's card chip")
                time.sleep(1.0)
                on = H.js(self.PARTS)
            except qa.QAError as e:
                on = {"error": str(e)}
            ok = off == {"panel": False, "button": False} and on == {"panel": True, "button": True}
            out.append(rec(self.T, wname, mode, "panel and button 1 s after the plugin mounts", ok,
                           "off %r, on %r" % (off, on)))
        self.assertTrue(all(out), bad(self.T))


# ---------------------------------------------------------------- phone and ellipsis fixes

def midword(p, where):
    return [c for c in p["cuts"] if c["mid"] and where in c["where"]]


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class PhoneAndEllipsis(Base):
    def test_phone_sprint_name_not_cut_mid_word(self):
        T = "qa-bug-phone-sprint-name-cut-mid-word"
        out = []
        for project in (P, LONG_P()):
            for mode in lib.MODES:
                size("390", mode)
                H.nav("/", project, "!!document.querySelector('#board .card')")
                for theme in ("default", "foolscap", "sightline"):
                    H.set_look(theme, mode, mode)
                    p = s18.probe(H)
                    cuts = midword(p, "sprint-name")
                    name = H.js("(document.getElementById('sprint-name') || {}).textContent")
                    out.append(rec(T, "390", mode, "%s, %s: sprint name" % ("long" if project != P else project, theme),
                                   not cuts, "%r; cuts %r" % (name, [c["shown"] for c in cuts])))
                H.set_look("default", "system", mode)
        self.assertTrue(all(out), bad(T))

    def test_update_line_and_triage_name_end_at_a_word(self):
        T = "qa-bug-ellipsis-cuts-words-in-update-and-triage"
        out = []
        for wname in ("1440", "1024"):
            for mode in lib.MODES:
                size(wname, mode)
                H.nav("/", P, "!!document.querySelector('#board .card')")
                for theme in ("default", "gruvbox", "gloaming", "foolscap"):
                    H.set_look(theme, mode, mode)
                    cuts = midword(s18.probe(H), "su-text")
                    out.append(rec(T, wname, mode, "update line, %s" % theme, not cuts,
                                   [c["shown"] for c in cuts] or "no mid-word cut"))
                H.set_look("default", "system", mode)
        for mode in lib.MODES:
            size("390", mode)
            H.nav("/triage", P, "!!document.querySelector('.triage-pick')")
            for theme in ("default", "sightline"):
                H.set_look(theme, mode, mode)
                cuts = midword(s18.probe(H), "triage-task-name")
                out.append(rec(T, "390", mode, "Triage task name, %s" % theme, not cuts,
                               [c["shown"] for c in cuts] or "no mid-word cut"))
            H.set_look("default", "system", mode)
        self.assertTrue(all(out), bad(T))

    def test_requests_command_on_a_phone(self):
        T = "qa-bug-phone-show-requests-command-does-nothing"
        out = []
        for mode in lib.MODES:
            size("390", mode)
            got = s18.requests_by_command(H)
            ok = ((got["open"] and got["drawn"]) or got["ask"]) and got["focusDrawn"]
            out.append(rec(T, "390", mode, "Show requests to the PM", ok, got))
            H.close_dialogs()
        self.assertTrue(all(out), bad(T))

    def test_filters_controls_reachable_on_a_phone(self):
        T = "qa-bug-phone-filters-taller-than-screen"
        s14lib = lib.s14lib
        out = []
        for mode in lib.MODES:
            size("390", mode)
            s14lib.clear_prefs(H)
            H.nav("/", P, "!!document.querySelector('#board .card')")
            if H.attr("#filters-toggle", "aria-expanded") != "true":
                H.click("#filters-toggle")
                time.sleep(0.4)
            unreach = H.js(r"""(() => {
              const vh = innerHeight, out = [];
              const ctl = [...document.querySelectorAll('#filter-row button, #filter-row input, #filter-row select,'
                + ' header.top [id^=filters] button, header.top [id^=filters] select, header.top [id^=filters] a')]
                .filter(n => n.getClientRects().length && getComputedStyle(n).visibility !== 'hidden');
              for (const n of ctl) { n.scrollIntoView({block: 'nearest'}); const r = n.getBoundingClientRect();
                if (r.top < -1 || r.bottom > vh + 1) out.push((n.id || n.className || n.tagName) + ' ' + Math.round(r.top)); }
              return { n: ctl.length, out: out, head: Math.round(document.querySelector('header.top').getBoundingClientRect().height), vh: vh };
            })()""")
            try:
                s14lib.toggle_by_click(H)
                on = s14lib.state(H)["on"]
            except Exception as e:  # noqa: BLE001
                on = "error: %s" % str(e)[:100]
            ok = on is True and not unreach["out"]
            out.append(rec(T, "390", mode, "every Filters control on screen, Simple view by a tap", ok,
                           "Simple view on: %s; %r" % (on, unreach)))
            if on is True:
                s14lib.toggle_by_key(H)
            s14lib.close_filters(H)
        self.assertTrue(all(out), bad(T))


def LONG_P():
    return lib.LONG


# ---------------------------------------------------------------- squad archive

def squads_page():
    H.nav("/squads", P, "!!document.querySelector('.squad-card') && !!document.getElementById('sq-arch-toggle')")


def arch_toggle(on):
    if H.js("document.getElementById('sq-arch-toggle').checked") != on:
        H.click("#sq-arch-toggle")
    H.wait("document.getElementById('sq-arch-toggle').checked === %s" % ("true" if on else "false"), what="toggle")
    time.sleep(0.3)


def card(name):
    return '#squads-grid .squad-card[data-squad="%s"]' % name


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class SquadArchive(Base):
    """squad-archive-board (and -core seen from the board): at each width
    and mode: archive with nothing open (mouse, or keys at 1024) and Undo;
    archive and stay hidden by default with the count line; Show archived
    (dimmed, with Restore) and restore; the warning for open work; an
    archived squad's own page with its tasks and its thread readable; the
    squad filter."""

    T = "squad-archive-board"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.res = {k: [] for k in ("undo", "hidden", "toggle", "restore", "warning", "history", "filter", "remember")}
        for wname in lib.WIDTHS:
            for mode in lib.MODES:
                size(wname, mode)
                for k, fn in (("undo", cls.archive_undo), ("hidden", cls.archive_hidden), ("toggle", cls.show_archived),
                              ("restore", cls.restore), ("warning", cls.warning), ("history", cls.history),
                              ("filter", cls.filter_)):
                    try:
                        ok, ev, sh = fn(wname, mode)
                    except Exception as e:  # noqa: BLE001
                        ok, ev, sh = False, "error: %s" % str(e)[:200], None
                    cls.res[k].append(rec(cls.T, wname, mode, k, ok, ev, sh))
                progress("archive %s %s" % (wname, mode))
        # The toggle is remembered by the browser across a reload.
        size("1440", "light")
        squads_page()
        arch_toggle(True)
        squads_page()
        H.wait("document.querySelectorAll('.sq-arch-card').length >= 1", what="archived cards after reload")
        kept = H.js("document.getElementById('sq-arch-toggle').checked")
        cls.res["remember"].append(rec(cls.T, "1440", "light", "Show archived kept across a reload", kept, kept))
        arch_toggle(False)
        save()

    @staticmethod
    def archive_undo(wname, mode):
        from pmtool import squads
        squads_page()
        name = "docs"
        btn = card(name) + " .sq-arch-btn"
        if wname == "1024":
            lib.focus(H, btn)
            lib.enter(H)
        else:
            H.click(btn)
        p = card(name) + " .sq-arch-confirm"
        H.wait("document.querySelector('%s') && document.querySelector('%s').dataset.state === 'clear'" % (p, p),
               what="the clear confirm")
        msg = H.js("document.querySelector('%s .sq-arch-msg').textContent" % p)
        if wname == "1024":
            # Tab to Archive (after Cancel), Enter.
            for _ in range(4):
                lib.tab(H)
                if H.js("document.activeElement.classList.contains('sq-arch-go')"):
                    break
            lib.enter(H)
        else:
            H.click(p + " .sq-arch-go")
        H.wait("!document.querySelector('%s')" % card(name), what="card gone")
        H.wait("!document.getElementById('undo-toast').hidden", what="Undo toast")
        toast = H.js("document.getElementById('undo-text').textContent")
        c = conn()
        arch = squads.is_archived(c, P, name)
        c.close()
        sh = shot("archive-undo-%s" % wname) if mode == "light" else None
        H.click("#undo-btn")
        H.wait("!!document.querySelector('%s')" % card(name), what="card back after Undo")
        c = conn()
        back = not squads.is_archived(c, P, name)
        c.close()
        ok = arch and back and "Archived squad docs" in toast and msg == "Archive squad docs?"
        return ok, "confirm %r; toast %r; archived %s, after Undo live %s" % (msg, toast, arch, back), sh

    @staticmethod
    def archive_hidden(wname, mode):
        from pmtool import squad_archive as sa, squad_messages as sm, squads
        name = lib.LONG_SQUAD_ARCH
        c = conn()
        if not squads.is_archived(c, P, name):
            sa.archive(c, P, name, yes=True, caller=sm.board_caller())
        c.close()
        squads_page()
        arch_toggle(False)
        shown = H.js("!!document.querySelector('%s')" % card(name))
        line = H.js("document.getElementById('sq-arch-count').textContent")
        st, body = H.api("GET", "/api/squads/%s" % P)
        listed = name in json.dumps(body) if st == 200 else None
        ok = not shown and bool(re.match(r"^\d+ archived squads? not shown$", line))
        return ok, "card shown %s, line %r, in /api/squads %s" % (shown, line, listed), None

    @staticmethod
    def show_archived(wname, mode):
        name = lib.LONG_SQUAD_ARCH
        squads_page()
        arch_toggle(True)
        sel = '.sq-arch-card[data-archived-squad="%s"]' % name
        H.wait("!!document.querySelector('%s')" % sel, what="archived card")
        st = H.js("""(() => { const c = document.querySelector('%s'); const s = getComputedStyle(c);
          const order = [...document.getElementById('squads-grid').children].map(n => n.classList.contains('sq-arch-card') ? 'A'
            : n.classList.contains('sq-arch-head') ? 'H' : 'L').join('');
          return { border: s.borderTopStyle, shadow: s.boxShadow, restore: !!c.querySelector('.sq-arch-restore'), order: order,
                   status: (c.querySelector('.sq-arch-status') || {}).textContent }; })()""" % sel)
        H.js("document.querySelector('%s').scrollIntoView({block: 'center'}), 1" % sel)
        sh = shot("archived-shown-%s" % wname) if mode == "light" else None
        # Apart (after the live cards, under a head) and dimmed (a dashed
        # edge on the lane's fill, no shadow: 860-squad-archive.css).
        ok = (st["restore"] and bool(re.match(r"^L+HA+$", st["order"])) and st["border"] == "dashed"
              and st["shadow"] == "none" and not overflow())
        return ok, st, sh

    @staticmethod
    def restore(wname, mode):
        from pmtool import squads
        name = lib.LONG_SQUAD_ARCH
        squads_page()
        arch_toggle(True)
        sel = '.sq-arch-card[data-archived-squad="%s"]' % name
        H.wait("!!document.querySelector('%s')" % sel, what="archived card")
        H.click(sel + " .sq-arch-restore")
        H.wait("!!document.querySelector('%s')" % card(name), what="restored card")
        c = conn()
        live = not squads.is_archived(c, P, name)
        c.close()
        toast = H.js("document.getElementById('undo-text').textContent")
        arch_toggle(False)
        return live and "Restored squad" in toast, "live %s, toast %r" % (live, toast), None

    @staticmethod
    def warning(wname, mode):
        from pmtool import squads
        squads_page()
        H.click(card("web") + " .sq-arch-btn")
        p = card("web") + " .sq-arch-confirm"
        H.wait("['open','unknown'].includes((document.querySelector('%s') || {dataset: {}}).dataset.state)" % p,
               what="the warning")
        st = H.js("""(() => { const p = document.querySelector('%s');
          return { state: p.dataset.state, msg: p.querySelector('.sq-arch-msg').textContent,
                   items: [...p.querySelectorAll('.sq-arch-items li')].map(n => n.textContent),
                   buttons: [...p.querySelectorAll('.sq-arch-acts button')].filter(n => n.offsetParent).map(n => n.textContent),
                   focus: document.activeElement.className }; })()""" % p)
        sh = shot("archive-warning-%s" % wname) if mode == "light" else None
        lib.escape(H)
        H.wait("document.querySelector('%s').hidden" % p, what="warning closed")
        c = conn()
        live = not squads.is_archived(c, P, "web")
        c.close()
        ok = (st["state"] == "open" and "still has open work" in st["msg"] and
              any("Header nav on the squad page" in i for i in st["items"]) and
              st["buttons"] == ["Cancel", "Archive anyway"] and live and not overflow())
        return ok, st, sh

    @staticmethod
    def history(wname, mode):
        H.nav("/squad/old", P, "document.getElementById('sq-arch-banner') && !document.getElementById('sq-arch-banner').hidden")
        H.wait("document.querySelectorAll('#board .card').length > 0", what="old's tasks")
        cards = H.js("[...document.querySelectorAll('#board .card .card-title')].map(n => n.textContent)")
        crumb = H.js("document.getElementById('crumb-status').textContent")
        H.click(".sq-crumb-btn")
        H.wait("document.getElementById('sq-thread').open && !!document.querySelector('#sq-msgs .sq-msg[data-id]')",
               what="old's thread")
        time.sleep(0.4)
        text = H.js("document.getElementById('sq-thread').innerText")
        compose = H.js("document.querySelector('#sq-thread .sq-compose').hidden")
        lib.escape(H)
        ok = ("Understood: no more report work." in text and compose and crumb == "Archived" and
              "Old report charts" in " ".join(cards) and not overflow())
        return ok, "crumb %r, tasks %r, thread readable %s, compose hidden %s" % (
            crumb, cards[:3], "Understood: no more report work." in text, compose), None

    @staticmethod
    def filter_(wname, mode):
        H.nav("/", P, "!!document.querySelector('#board .card')")
        opts = H.js("[...document.getElementById('squad').options].map(o => o.value)")
        H.nav("/squad/old", P, "!document.getElementById('crumb').hidden")
        texts = H.js("[...document.getElementById('squad').options].map(o => o.textContent)")
        ok = "old" not in opts and "web" in opts and "old (archived)" in texts
        return ok, "board picker %r; on /squad/old %r" % (opts, [t for t in texts if "old" in t]), None

    def all_ok(self, k, n=6):
        self.assertEqual(len(self.res[k]), n)
        self.assertTrue(all(self.res[k]), [x for x in bad(self.T) if " %s:" % k in x])

    def test_archive_then_undo(self):
        self.all_ok("undo")

    def test_hidden_by_default(self):
        self.all_ok("hidden")

    def test_show_archived(self):
        self.all_ok("toggle")

    def test_restore(self):
        self.all_ok("restore")

    def test_warning_when_work_is_open(self):
        self.all_ok("warning")

    def test_history_kept(self):
        self.all_ok("history")

    def test_squad_filter(self):
        self.all_ok("filter")

    def test_toggle_remembered(self):
        self.all_ok("remember", 1)


# ---------------------------------------------------------------- roadmap move

def rm_load():
    H.nav("/roadmap", lib.PLAN, "document.querySelectorAll('.rm-group[data-group=planned] .rm-item').length >= 6")
    time.sleep(0.4)


def planned():
    c = conn()
    try:
        return lib.sprint_order(c, status="planned")
    finally:
        c.close()


def gsel(title, inner=""):
    c = conn()
    try:
        return lib.goal_sel(c, title, inner)
    finally:
        c.close()


def until(fn, timeout=12):
    end = time.monotonic() + timeout
    v = None
    while time.monotonic() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.15)
    return v


def menu(title, label):
    H.click(gsel(title, ".rm-move"))
    H.wait("!document.getElementById('rm-move-menu').hidden", what="Move menu")
    H.js("[...document.querySelectorAll('#rm-move-menu [role=menuitem]')].filter(n => n.textContent === %s)[0].click(), 1"
         % json.dumps(label))
    time.sleep(0.3)


def ctrl_z():
    H.js("(() => { const t = document.getElementById('roadmap-title') || document.querySelector('.rm-head h2, .page-head h2');"
         " if (t) { t.setAttribute('tabindex', t.getAttribute('tabindex') || '-1'); t.focus(); } return 1; })()")
    lib.press(H, "z", code="KeyZ", vk=90, mods=2)


START = ["Sprint 3", "Sprint 4", "Sprint 5", "Sprint 6", "Sprint 7", "Hardening"]


def reset_order():
    if planned() != START:
        from pmtool import roadmap_order
        c = conn()
        try:
            roadmap_order.undo(c, lib.PLAN)
        except Exception as e:  # noqa: BLE001
            OUT["notes"].append("roadmap reset failed: %s" % e)
        finally:
            c.close()


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class RoadmapMove(Base):
    """roadmap-reorder-board (and -store seen from the board): the grip's
    arrows, Alt+Shift+arrow on Move, a mouse drag, Move to top with the
    warning (Esc, then Move anyway), Undo (Ctrl+Z and the toast), the
    board's sprint picker in the new order without a reload, the fixed
    rows; on a phone the step buttons instead of a drag."""

    T = "roadmap-reorder-board"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.res = {k: [] for k in ("keys", "altshift", "drag", "warning", "picker", "fixed", "phone", "drawn")}
        for wname in lib.WIDTHS:
            for mode in lib.MODES:
                size(wname, mode)
                steps = ((("phone", cls.phone),) if wname == "390" else
                         (("keys", cls.keys), ("altshift", cls.altshift), ("drag", cls.drag), ("warning", cls.warning)))
                steps += (("fixed", cls.fixed), ("drawn", cls.drawn))
                for k, fn in steps:
                    reset_order()
                    try:
                        rm_load()
                        ok, ev, sh = fn(wname, mode)
                    except Exception as e:  # noqa: BLE001
                        ok, ev, sh = False, "error: %s" % str(e)[:200], None
                    cls.res[k].append(rec(cls.T, wname, mode, k, ok, ev, sh))
                progress("roadmap %s %s" % (wname, mode))
        reset_order()
        save()

    @staticmethod
    def keys(wname, mode):
        lib.focus(H, gsel("Offline board", ".rm-grip"))
        lib.arrow(H, True)
        a = until(lambda: planned() == ["Sprint 3", "Sprint 4", "Sprint 5", "Sprint 7", "Sprint 6", "Hardening"])
        ann = H.js("document.getElementById('announcer').textContent")
        foc = H.js("(() => { const a = document.activeElement; return a.classList.contains('rm-grip') ?"
                   " a.closest('.rm-item').querySelector('.rm-title').textContent : a.className; })()")
        lib.arrow(H, False)
        b = until(lambda: planned() == START)
        ok = bool(a) and bool(b) and foc == "Offline board" and "Moved “Offline board” to position" in ann
        return ok, "Up: %s, focus %r, said %r; Down back: %s" % (bool(a), foc, ann[:90], bool(b)), None

    @staticmethod
    def altshift(wname, mode):
        lib.focus(H, gsel("Insights v2", ".rm-move"))
        lib.arrow(H, False, mods=1 | 8)
        a = until(lambda: planned()[:5] == ["Sprint 3", "Sprint 4", "Sprint 6", "Sprint 7", "Sprint 5"])
        got = planned()
        time.sleep(0.5)
        ctrl_z()
        b = until(lambda: planned() == START)
        return bool(a) and bool(b), "Alt+Shift+Down: %r; Ctrl+Z back: %s" % (got, bool(b)), None

    @staticmethod
    def drag(wname, mode):
        grip = gsel("Offline board", ".rm-grip")
        target = gsel("Insights v2", ".rm-card") if H.exists(gsel("Insights v2", ".rm-card")) else gsel("Insights v2")
        H.js("document.querySelector(%s).scrollIntoView({block: 'center'}), 1" % json.dumps(grip))
        line = lib.mouse_drag(H, grip, "document.querySelector(%s).getBoundingClientRect().top + 4" % json.dumps(target))
        a = until(lambda: planned()[:4] == ["Sprint 3", "Sprint 4", "Sprint 7", "Sprint 5"])
        got = planned()
        toast = H.js("document.getElementById('undo-toast').hidden ? '' : document.getElementById('undo-text').textContent")
        sh = shot("move-toast-%s" % wname) if mode == "light" else None
        H.click("#undo-btn")
        b = until(lambda: planned() == START)
        ok = bool(a) and bool(b) and "Sprint 7 runs before Sprint 5" in toast and "safe" not in toast.lower()
        return ok, "drop line %s; %r; toast %r; Undo back %s" % (line, got, toast[:120], bool(b)), sh

    @staticmethod
    def warning(wname, mode):
        before = planned()
        menu("Real Codex runs", "Move to top")
        H.wait("!!document.querySelector('.rm-move-confirm')", 10, what="the warning")
        text = H.js("document.querySelector('.rm-move-confirm').innerText")
        sh = shot("move-warning-%s" % wname) if mode == "light" else None
        lib.escape(H)
        H.wait("!document.querySelector('.rm-move-confirm')", what="warning closed")
        same = planned() == before
        menu("Real Codex runs", "Move to top")
        H.wait("!!document.querySelector('.rm-move-confirm .rm-move-go')", 10, what="Move anyway")
        H.click(".rm-move-confirm .rm-move-go")
        moved = until(lambda: planned()[0] == "Sprint 6")
        # The board's sprint picker follows without a reload.
        H.js("document.getElementById('nav-board').click(), 1")
        H.wait("!!document.getElementById('sprint') && document.getElementById('sprint').options.length > 2",
               what="sprint picker")
        time.sleep(0.6)
        opts = H.js("[...document.getElementById('sprint').options].map(o => o.textContent)")
        pos = [i for i, o in enumerate(opts) if o.startswith("Sprint 6")], [i for i, o in enumerate(opts)
                                                                               if o.startswith("Sprint 3")]
        picker = bool(pos[0] and pos[1] and pos[0][0] < pos[1][0])
        RoadmapMove.res["picker"].append(rec(RoadmapMove.T, wname, mode, "picker",
                                             picker, "sprint picker after the move: %r" % opts[:8]))
        ok = ("Sprint 6 would run before work it builds on" in text and "depends on “Search index” (Sprint 4)" in text
              and same and bool(moved))
        return ok, "warning %r; Esc left the order %s; Move anyway: %s" % (
            text.replace("\n", " ")[:160], same, bool(moved)), sh

    @staticmethod
    def fixed(wname, mode):
        st = H.js("""(() => { const rows = [...document.querySelectorAll('.rm-group[data-group=planned] .rm-item.is-fixed')];
          return rows.map(r => ({ title: r.querySelector('.rm-title').textContent, grip: !!r.querySelector('.rm-grip, .rm-move'),
            why: (r.querySelector('.rm-fixed') || {getAttribute: () => null}).getAttribute('aria-label'), tip: r.title })); })()""")
        active = [r for r in st if r["title"] == "Header and phone"]
        ok = bool(active) and not active[0]["grip"] and active[0]["why"] == "Sprint 2 is running: its goal cannot be moved"
        return ok, st, None

    @staticmethod
    def phone(wname, mode):
        grip_shown = H.js("!!document.querySelector(%s).offsetParent" % json.dumps(gsel("Offline board", ".rm-grip")))
        up = gsel("Offline board", ".rm-step-up")
        hgt = H.js("document.querySelector(%s).getBoundingClientRect().height" % json.dumps(up))
        H.click(up)
        a = until(lambda: planned()[3:5] == ["Sprint 7", "Sprint 6"])
        sh = shot("move-phone-%s" % mode) if True else None
        H.click(gsel("Offline board", ".rm-step-down"))
        b = until(lambda: planned() == START)
        menu("Offline board", "Move to top")
        c = until(lambda: planned()[0] == "Sprint 7")
        H.wait("!document.getElementById('undo-toast').hidden", what="Undo toast")
        H.click("#undo-btn")
        d = until(lambda: planned() == START)
        ok = not grip_shown and hgt >= 44 and all((a, b, c, d)) and not overflow()
        return ok, "grip shown %s, step button %d px, up/down %s/%s, menu top %s, Undo %s" % (
            grip_shown, hgt, bool(a), bool(b), bool(c), bool(d)), sh

    @staticmethod
    def drawn(wname, mode):
        return not overflow(), "no horizontal overflow on the Roadmap", None

    def all_ok(self, k, n):
        self.assertEqual(len(self.res[k]), n)
        self.assertTrue(all(self.res[k]), [x for x in bad(self.T) if " %s:" % k in x])

    def test_keyboard_move(self):
        self.all_ok("keys", 4)

    def test_alt_shift_to_bottom_and_ctrl_z(self):
        self.all_ok("altshift", 4)

    def test_drag_and_undo(self):
        self.all_ok("drag", 4)

    def test_warning_and_move_anyway(self):
        self.all_ok("warning", 4)

    def test_sprint_picker_follows(self):
        self.all_ok("picker", 4)

    def test_fixed_rows(self):
        self.all_ok("fixed", 6)

    def test_phone_buttons(self):
        self.all_ok("phone", 2)

    def test_no_overflow(self):
        self.all_ok("drawn", 6)


# ---------------------------------------------------------------- header rule

HDR_WIDTHS = (320, 390, 640, 641, 768, 1023, 1024, 1279, 1280, 1439, 1440, 1600, 1920)
HDR = {"rules": []}
VIEWS = s18.VIEWS + (("archived-squad", "/squad/old", "!document.getElementById('crumb').hidden"),)


def run_header():
    if HDR.get("done"):
        return HDR
    for project in (lib.LONG, P):
        for touch in (False, True):
            for view, path, ready in VIEWS:
                if view == "archived-squad" and project != P:
                    continue
                path = path.replace("{squad}", s18.SQUAD_OF[project])
                H.close_dialogs()
                H.size_px(1920, 900, touch=touch, scheme="light")
                try:
                    H.nav(path, project, ready, quick=True)
                    time.sleep(0.6)
                except Exception as e:  # noqa: BLE001
                    HDR["rules"].append("%s %s: did not open: %s" % (project[:6], view, str(e)[:100]))
                    continue
                for w in reversed(HDR_WIDTHS):
                    H.size_px(w, 800 if w <= 640 else 900, touch=touch)
                    s18.settle_frame(H)
                    st = H.js(s18.HEADER_JS)
                    bad_ = s18.header_rules(st, w, touch)
                    tag = "%s %s %d %s" % ("long" if project == lib.LONG else project, view, w, "touch" if touch else "mouse")
                    HDR["rules"] += ["%s: %s" % (tag, b) for b in bad_]
            progress("header %s %s" % (project[:6], touch))
    HDR["done"] = True
    return HDR


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class HeaderRule(Base):
    """The header rule (docs/design/direction.md, Header) on every view,
    the archived squad's page included, at 13 widths 320-1920, mouse and
    touch, on the long-named project with three-digit counts and on demo:
    one row, never wider than the window, every control named, the view
    links giving way last-first (qa-bug-nav-later-link-stays-after-one-
    gives-way)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        run_header()
        for wname in lib.WIDTHS:
            sub = [r for r in HDR["rules"] if (" %s " % wname) in r]
            rec("header rule", wname, "light", "%d views x mouse/touch x 2 projects" % len(VIEWS), not sub,
                sub[:2] or "one row, no overflow, all named")
        nav = [r for r in HDR["rules"] if re.search(r"shows after a hidden link|the current page's link", r)]
        rec("qa-bug-nav-later-link-stays-after-one-gives-way", "-", "light", "order of giving way, 13 widths",
            not nav, nav[:2] or "last link gives way first; current page's never")
        save()

    def test_header_rule_on_every_view(self):
        self.assertEqual(HDR["rules"], [])

    def test_bug_nav_later_link_stays_after_one_gives_way(self):
        self.assertEqual([r for r in HDR["rules"] if re.search(r"shows after a hidden link|the current page's link", r)],
                         [])


# ---------------------------------------------------------------- keyboard and names

def _needs_form():
    c = conn()
    k = lib.make_needs(c, "kb%d" % int(time.time() * 1000 % 100000))
    c.close()
    needs_load(H_w[0], "light")
    lib.focus(H, lib.row_sel(k["yours"]))
    lib.enter(H)
    time.sleep(0.4)


def _archive_confirm():
    squads_page()
    H.click(card("web") + " .sq-arch-btn")
    H.wait("!document.querySelector('%s .sq-arch-confirm').hidden" % card("web"), what="confirm")


def _archived_list():
    squads_page()
    arch_toggle(True)


H_w = ["1440"]
# Rings drawn on a child's pseudo-element, which FOCUS_NOW_JS cannot see:
# (focus stop as tab_walk names it, stylesheet, the rule that draws it).
PSEUDO_RINGS = (
    ('div#rm-resize.rm-resize "Resize the dialogue"', "css/808-roadmap-resize.css",
     ".rm-resize:focus-visible .rm-resize-line::after { background: var(--focus); outline: var(--focus-ring);"),
)


def pseudo_ring(stop):
    for name, sheet, rule in PSEUDO_RINGS:
        if stop.startswith(name) and rule in (ROOT / "pmtool" / "static" / sheet).read_text(encoding="utf-8"):
            return True
    return False
# (name, open, focus scope or None)
NEW_SURFACES = (
    ("needs form", _needs_form, "#needs-strip"),
    ("archive confirm", _archive_confirm, None),
    ("archived list", _archived_list, None),
    ("roadmap", rm_load, None),
    ("thread", lambda: open_thread("web"), "#sq-thread"),
)


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class KeyboardAndNames(Base):
    """The new surfaces at 390 / 1024 / 1440: real Tab presses reach every
    control and each stop shows a ring; Chrome's AX tree names every
    control, none in capitals."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.found = {"missed": [], "noring": [], "hidden": [], "unnamed": [], "capital": []}
        for wname in lib.WIDTHS:
            H_w[0] = wname
            for name, opener, scope in NEW_SURFACES:
                size(wname, "light")
                try:
                    opener()
                except Exception as e:  # noqa: BLE001
                    cls.found["missed"].append("%s %s: could not open: %s" % (name, wname, str(e)[:120]))
                    continue
                names = s18.ax_names(H, scope)
                walk = s18.tab_walk(H, scope) if name != "needs form" else s18.tab_walk(H, None)
                tag = "%s %s" % (name, wname)
                found = {"missed": walk["missed"], "noring": [x for x in walk["noring"] if not pseudo_ring(x)],
                         "hidden": walk["hidden"],
                         "unnamed": names["unnamed"], "capital": names["capital"]}
                for k, v in found.items():
                    cls.found[k] += ["%s: %s" % (tag, x) for x in v]
                rec("keyboard and names", wname, "light", name, not any(found.values()),
                    "%d stops, %d presses; %s" % (walk["cands"], walk["steps"],
                                                  {k: v[:2] for k, v in found.items() if v} or "all reached, rings, named"))
                if name == "archived list":
                    arch_toggle(False)
                H.close_dialogs()
                progress("keys %s" % tag)
        save()

    def test_tab_reaches_every_control(self):
        self.assertEqual(self.found["missed"], [])

    def test_every_stop_shows_a_ring(self):
        self.assertEqual(self.found["noring"], [])

    def test_focus_never_on_something_hidden(self):
        self.assertEqual(self.found["hidden"], [])

    def test_every_control_named(self):
        self.assertEqual(self.found["unnamed"], [])

    def test_no_name_in_capitals(self):
        self.assertEqual(self.found["capital"], [])


# ---------------------------------------------------------------- docs

DOC_STRINGS = [
    ("README.md", 'appear at the top of the line, with "Open sprint"'),
    ("README.md", "The **mode** (System / Light / Dark, in the header)"),
    ("README.md", "docs/design/shots/after/desk-light.png"),
    ("README_AGENTS.md", "`Shift+V` opens the display options and `Ctrl+B` (`⌘B`) switches"),
    ("README_AGENTS.md", "the System / Light / Dark buttons at the right of the header (labelled \"Mode\""),
    ("README_AGENTS.md", "- **Board:** the mode (System / Light / Dark) first, card density"),
    ("CONTRIBUTING.md", "Anywhere 10, On a card 20, Move menu 30"),
]
# Deliberate mentions of the old name (rename-to-skillpm: "formerly
# ServicePM", the old data home).
OLD_NAME_OK = re.compile(r"formerly ServicePM|\.servicepm|ServicePM \(the old|was ServicePM|renamed .*ServicePM|"
                         r"ServicePM.{0,40}(renamed|old name)|old name.{0,40}ServicePM", re.I)


class DocsVsBoard(unittest.TestCase):
    """readme-screenshots and the three docs bugs, read from the files
    (no browser): the strings the Sprint 18 list found are gone, no stray
    ServicePM, README's images retaken after the board changes they show."""

    def hits(self, doc):
        text = (ROOT / doc).read_text(encoding="utf-8")
        return ["%s:%d %r" % (doc, n, old) for f, old in DOC_STRINGS if f == doc
                for n, line in enumerate(text.splitlines(), 1) if old in line]

    def test_readme_pass2_strings_gone(self):
        """qa-bug-docs-readme-pass2"""
        h = self.hits("README.md")
        rec("qa-bug-docs-readme-pass2", "-", "-", "Sprint 18 strings gone", not h, h or "none left")
        self.assertEqual(h, [])

    def test_readme_agents_pass2_strings_gone(self):
        """qa-bug-docs-readme-agents-pass2"""
        h = self.hits("README_AGENTS.md")
        rec("qa-bug-docs-readme-agents-pass2", "-", "-", "Sprint 18 strings gone", not h, h or "none left")
        self.assertEqual(h, [])

    def test_contributing_sections_listed(self):
        """qa-bug-docs-contributing-shortcut-sections: every board-wide
        section of the shortcuts dialog (order 60 and under; a page's own
        sections are left to the grep the doc gives) is in CONTRIBUTING.md's
        list, spelled as the files spell it."""
        text = (ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
        titles = set()
        for f in (ROOT / "pmtool" / "static" / "shortcuts").glob("*.html"):
            for m in re.finditer(r'<!--\s*section\s+order="(\d+)"\s+title="([^"]+)"', f.read_text(encoding="utf-8")):
                if int(m.group(1)) <= 60:
                    titles.add("`%s` %s" % (m.group(2), m.group(1)))
        missing = sorted(t for t in titles if t not in text)
        h = self.hits("CONTRIBUTING.md")
        rec("qa-bug-docs-contributing-shortcut-sections", "-", "-", "section titles listed",
            not missing and not h, missing or h or "%d titles, all listed" % len(titles))
        self.assertEqual(h, [])
        self.assertEqual(missing, [])

    def test_no_stray_old_name(self):
        """rename-to-skillpm: README.md, README_AGENTS.md, CONTRIBUTING.md
        name ServicePM only on purpose."""
        out = []
        for doc in ("README.md", "README_AGENTS.md", "CONTRIBUTING.md", "pmtool/static/index.html"):
            for n, line in enumerate((ROOT / doc).read_text(encoding="utf-8").splitlines(), 1):
                if "ServicePM" in line and not OLD_NAME_OK.search(line):
                    out.append("%s:%d %s" % (doc, n, line.strip()[:120]))
        rec("rename-to-skillpm", "-", "-", "no stray ServicePM in the READMEs", not out, out[:3] or "none")
        self.assertEqual(out, [])

    def readme_images(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        return re.findall(r"!\[[^\]]*\]\(([^)]+\.(?:png|gif))\)", text)

    def test_readme_images_exist_and_small(self):
        out = []
        for img in self.readme_images():
            p = ROOT / img
            sz = None
            if p.is_file() and p.suffix == ".png":
                sz = lib.png_size(p)
            elif p.is_file():
                with p.open("rb") as f:
                    header = f.read(10)
                if len(header) == 10 and header[:6] in (b"GIF87a", b"GIF89a"):
                    sz = (int.from_bytes(header[6:8], "little"),
                          int.from_bytes(header[8:10], "little"))
            ok = sz is not None and p.stat().st_size < 600_000
            out.append(rec("readme-screenshots", "-", "-", "image " + img, ok,
                           "%s px, %d KB" % (sz, p.stat().st_size // 1024) if sz else "missing"))
        self.assertTrue(out and all(out))

    def test_bug_readme_roadmap_shot_predates_move(self):
        """qa-bug-docs-readme-roadmap-shot-predates-move (fixed on main
        2026-11-30; mark removed by qa-remove-expected-failure-marks): the README's
        images show the board as it is: each was retaken after the last
        change to what it shows. The Roadmap image (d394305) predates
        roadmap-reorder-board (3e7f406), which gave every planned goal that
        has not started a grip and a Move button: in the image "Front desk
        calendar" (planned, not started) has neither (RoadmapMove shows
        both on the board now)."""
        need = {"docs/design/shots/readme/roadmap.gif": ("3e7f406", "roadmap-reorder-board")}
        out = []
        for img, (rev, why) in need.items():
            if img not in self.readme_images():
                continue
            last = lib.last_commit(img)
            if not last and (ROOT / img).is_file():
                self.skipTest("no git history for the new recording yet")
            ok = bool(last) and lib.git_ancestor(rev, last)
            out.append(rec("readme-screenshots", "-", "-", "retaken after " + why, ok,
                           "%s last changed in %s; %s %s" % (img, last[:7], rev, "is before it" if ok else "is not")))
        self.assertTrue(all(out), [r["evidence"] for r in OUT["rows"] if not r["ok"] and r["task"] == "readme-screenshots"])

    def test_readme_agents_says_how_to_retake(self):
        text = (ROOT / "README_AGENTS.md").read_text(encoding="utf-8")
        n = len(re.findall(r"board_gifs\.py", text))
        rec("readme-screenshots", "-", "-", "README_AGENTS.md says how to retake them", n >= 1,
            "%d mention(s) of scripts/board_gifs.py" % n)
        self.assertGreaterEqual(n, 1)


if __name__ == "__main__":
    unittest.main()
