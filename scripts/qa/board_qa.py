#!/usr/bin/env python3
"""QA harness for the board's core surfaces in a real (headless) browser.

Usage:
    python3 scripts/qa/board_qa.py sweep --out DIR [--widths 390,1024,1440]
                                         [--themes light,dark] [--md FILE]
    python3 scripts/qa/board_qa.py serve      # seed + serve, print the URL

``Board`` (used by tests/qa/test_board_core.py) seeds a throwaway DB with
realistic data (closed, active and planned sprints, tasks in every status,
labels, sub-tasks, a duplicate and a related link, squads, runs, comments,
a merge, a second project), serves it with ``pmtool.server.BoardServer`` on
a free port (plugins mounted, so the burn-up shows) and drives headless
Chrome over the DevTools protocol, reusing the client in
``scripts/board_shots.py`` (Chrome, WebSocket, CDP).

Safety: ``PM_DB`` and ``PM_HOME`` point into the temp dir before anything
touches the store, and ``PM_CLAUDE_BIN`` is a copy of
``tests/fake_assistant.py`` (or a missing path with ``offline=True``), so no
real model is ever called. The real DB and the live board on 8765 are never
opened.

``sweep`` opens every surface at each width x theme, takes a screenshot,
and runs the layout checks (page overflow, header rows, overlay inside the
window, clipped text, text contrast). It writes ``results.json`` and the
PNGs to ``--out`` and, with ``--md``, the markdown matrix.

Standard library only. Not part of scripts/check.sh.
"""

import argparse
import base64
import contextlib
import http.client
import json
import os
import pathlib
import shutil
import stat
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]
for p in (str(ROOT), str(ROOT / "scripts"), str(ROOT / "scripts" / "qa")):
    if p not in sys.path:
        sys.path.insert(0, p)

import board_shots as bs  # noqa: E402  (the CDP client)
import proc_guard as proc_guard  # noqa: E402  (used by screenshot QA)

PROJECT = "shop"
OTHER_PROJECT = "blog"

# name -> (width, height, device scale factor, mobile)
VIEWPORTS = {390: (390, 844, 2, True), 1024: (1024, 768, 1, False),
             1280: (1280, 800, 1, False), 1440: (1440, 900, 1, False)}
WIDTHS = (390, 1024, 1440)
THEMES = ("light", "dark")

MODS = {"alt": 1, "ctrl": 2, "meta": 4, "shift": 8}
SPECIAL = {  # key -> (code, windowsVirtualKeyCode, text)
    "Enter": ("Enter", 13, "\r"), "Escape": ("Escape", 27, None),
    "Tab": ("Tab", 9, None), "Backspace": ("Backspace", 8, None),
    "ArrowDown": ("ArrowDown", 40, None), "ArrowUp": ("ArrowUp", 38, None),
    "ArrowLeft": ("ArrowLeft", 37, None),
    "ArrowRight": ("ArrowRight", 39, None),
    "Home": ("Home", 36, None), "End": ("End", 35, None),
    "F10": ("F10", 121, None), "ContextMenu": ("ContextMenu", 93, None),
    " ": ("Space", 32, " "), "?": ("Slash", 191, "?"), "/": ("Slash", 191, "/"),
}


def chrome_path():
    return bs.find_chrome()


class QAError(Exception):
    pass


class EventCDP(bs.CDP):
    """board_shots' CDP client, keeping the events it reads past (the base
    class drops them), so a test can wait for e.g. Input.dragIntercepted."""

    def __init__(self, ws):
        super().__init__(ws)
        self.events = []

    def call(self, method, **params):
        self.next_id += 1
        mid = self.next_id
        self.ws.send_text(json.dumps({"id": mid, "method": method,
                                      "params": params}))
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") != mid:
                if "method" in msg:
                    self.events.append(msg)
                    del self.events[:-300]
                continue
            if "error" in msg:
                raise bs.ShotError("%s: %s" % (method, msg["error"]))
            if method in ("Page.enable", "Page.disable"):
                self.page_on = method == "Page.enable"
            return msg.get("result", {})

    def take(self, name):
        """Remove and return the oldest event called ``name``, or None."""
        for i, m in enumerate(self.events):
            if m.get("method") == name:
                return self.events.pop(i).get("params", {})
        return None

    def wait_event(self, name, timeout=3.0):
        end = time.monotonic() + timeout
        while True:
            got = self.take(name)
            if got is not None or time.monotonic() > end:
                return got
            self.call("Runtime.evaluate", expression="1")  # pumps the socket
            time.sleep(0.03)


# ---------------------------------------------------------------- seed data

class Clock:
    """A fake db.now() while seeding, so events spread over days."""

    def __init__(self, start):
        self.t = start

    def __call__(self):
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.t))

    def step(self, hours):
        self.t += hours * 3600


LONG_TITLE = ("Make the product listing handle very long product names and "
              "translated descriptions without overflowing on narrow phones")
LONG_LABEL = "needs-design-review-from-team"  # 29 chars (max 32)

# slug, title, priority, owner, sprint, squad, labels
SHOP_TASKS = [
    # Sprint 1 (closed): all done
    ("s1-product-catalog", "Product catalog API", "P0", "worker", "Sprint 1", "core", ["api"]),
    ("s1-product-images", "Product image thumbnails", "P1", "worker", "Sprint 1", "web", []),
    ("s1-seed-data", "Seed data for local development", "P2", "pm", "Sprint 1", None, ["dx"]),
    ("s1-ci-pipeline", "CI pipeline with lint and tests", "P1", "worker", "Sprint 1", None, ["infra"]),
    # Sprint 2 (closed): all done
    ("s2-cart-api", "Cart API", "P0", "worker", "Sprint 2", "core", ["api"]),
    ("s2-cart-page", "Cart page", "P1", "worker", "Sprint 2", "web", ["ux"]),
    ("s2-login", "Login with email link", "P1", "worker", "Sprint 2", "core", ["auth"]),
    # Sprint 3 (active)
    ("checkout-redesign", "Redesign the checkout", "P0", "pm", "Sprint 3", "web", ["ux", "epic"]),
    ("checkout-address-form", "Address form with validation", "P1", "worker", "Sprint 3", "web", ["ux"]),
    ("checkout-summary", "Order summary panel", "P1", "worker", "Sprint 3", "web", []),
    ("checkout-coupon-field", "Coupon code field", "P2", "pm", "Sprint 3", "web", ["ux"]),
    ("cart-badge-count", "Show the item count on the cart badge", "P2", "pm", "Sprint 3", "web", ["bug"]),
    ("cart-count-badge", "Cart icon should show how many items", "P2", "pm", "Sprint 3", "web", ["bug"]),
    ("search-typo-tolerance", "Search tolerates typos", "P2", "pm", "Sprint 3", "core", ["search", "perf"]),
    ("payment-retry", "Retry failed card payments", "P0", "worker", "Sprint 3", "core", ["payments"]),
    ("order-history-page", "Order history page", "P1", "worker", "Sprint 3", "web", []),
    ("invoice-pdf", "Invoice PDF download", "P1", "you", "Sprint 3", "core", ["payments", "found-by-worker"]),
    ("shipping-rates-api", "Shipping rates from the carrier API", "P1", "worker", "Sprint 3", "core", []),
    ("tax-rules-eu", "EU VAT rules", "P0", "you", "Sprint 3", "core", ["payments", "needs design"]),
    ("refund-flow", "Refund flow for support staff", "P1", "pm", "Sprint 3", "core", []),
    ("login-rate-limit", "Rate-limit login attempts", "P1", "worker", "Sprint 3", "core", ["auth", "security"]),
    ("csv-export", "CSV export of orders", "P2", "worker", "Sprint 3", "core", []),
    ("long-names", LONG_TITLE, "P1", "worker", "Sprint 3", "web",
     ["bug", "ux", "found-by-worker", "perf", LONG_LABEL]),
    ("newsletter-signup", "Newsletter signup in the footer", "P2", "pm", "Sprint 3", "web", []),
    ("stock-alerts", "Email when an item is back in stock", "P2", "pm", "Sprint 3", None, []),
    # Sprint 4 (planned)
    ("wishlist", "Wishlist", "P1", "pm", "Sprint 4", "web", []),
    ("gift-cards", "Gift cards", "P2", "pm", "Sprint 4", "core", ["payments"]),
    # no sprint
    ("tech-debt-logging", "Structured logging", "P2", "pm", None, None, ["infra"]),
]

SHOP_STATUS = {
    "checkout-redesign": "in_progress", "checkout-address-form": "done",
    "checkout-summary": "in_progress", "checkout-coupon-field": "backlog",
    "payment-retry": "in_progress", "order-history-page": "in_progress",
    "invoice-pdf": "review", "shipping-rates-api": "review",
    "tax-rules-eu": "blocked", "refund-flow": "blocked",
    "login-rate-limit": "done", "csv-export": "done",
    "long-names": "backlog",
}


def seed(conn):
    """Fill ``conn`` with the QA data set. Returns a dict of facts the tests
    use (project names, slugs)."""
    from pmtool import comments, db, relations, runs, squads
    real_now = db.now
    clock = Clock(time.time() - 12 * 86400)
    db.now = clock
    try:
        db.upsert_project(conn, PROJECT, goal="An online shop: catalog, cart "
                          "and checkout", base="main", max_workers=3)
        for n in ("Sprint 1", "Sprint 2", "Sprint 3", "Sprint 4"):
            db.add_sprint(conn, PROJECT, n, goal="%s goal: ship the %s" % (
                n, {"Sprint 1": "catalog", "Sprint 2": "cart",
                    "Sprint 3": "new checkout", "Sprint 4": "extras"}[n]))
        squads.add_squad(conn, PROJECT, "web", goal="Storefront",
                         scope=["web/"])
        squads.add_squad(conn, PROJECT, "core", goal="APIs and payments",
                         scope=["api/"], max_workers=2)

        def add(row):
            slug, title, pri, owner, sprint, squad, labels = row
            db.add_task(conn, PROJECT, slug, title,
                        detail="%s. Done when it works end to end and a test "
                               "covers it." % title,
                        priority=pri, owner=owner, sprint=sprint, squad=squad,
                        labels=labels)

        rows = {r[0]: r for r in SHOP_TASKS}
        for sprint in ("Sprint 1", "Sprint 2"):
            db.start_sprint(conn, PROJECT, sprint)
            clock.step(2)
            for r in SHOP_TASKS:
                if r[4] == sprint:
                    add(r)
                    clock.step(1)
            for r in SHOP_TASKS:
                if r[4] == sprint:
                    db.update_task(conn, PROJECT, r[0], status="in_progress")
                    clock.step(3)
                    db.update_task(conn, PROJECT, r[0], status="done")
                    clock.step(2)
            clock.step(24)
            db.close_sprint(conn, PROJECT, sprint)
            clock.step(4)
        db.start_sprint(conn, PROJECT, "Sprint 3")
        clock.step(1)
        for r in SHOP_TASKS:
            if r[4] not in ("Sprint 1", "Sprint 2"):
                add(r)
                clock.step(2)
        # deps, sub-tasks, relations
        db.update_task(conn, PROJECT, "shipping-rates-api",
                       depends_on=["tax-rules-eu"])
        for kid in ("checkout-address-form", "checkout-summary",
                    "checkout-coupon-field"):
            relations.set_parent(conn, PROJECT, kid, "checkout-redesign")
        relations.relate(conn, PROJECT, "invoice-pdf", "related", "csv-export")
        # statuses, spread over the sprint
        for slug, st in SHOP_STATUS.items():
            fields = {"status": "in_progress" if st in ("review", "done")
                      else st}
            if st in ("in_progress", "review", "done"):
                fields["branch"] = "pm/" + slug
            if st == "blocked":
                fields["notes"] = ("Waiting on a decision from you: which VAT "
                                   "provider?" if rows[slug][3] == "you"
                                   else "Escalated: waiting on the PM.")
            db.update_task(conn, PROJECT, slug, **fields)
            clock.step(5)
            if st in ("review", "done"):
                db.update_task(conn, PROJECT, slug, status=st)
                clock.step(3)
        runs.start_run(conn, PROJECT, "payment-retry", model="opus")
        runs.start_run(conn, PROJECT, "csv-export", model="opus")
        runs.finish_run(conn, PROJECT, "csv-export", "failed")
        runs.start_run(conn, PROJECT, "shipping-rates-api", model="opus")
        runs.finish_run(conn, PROJECT, "shipping-rates-api", "ok")
        relations.relate(conn, PROJECT, "cart-count-badge", "duplicate",
                         "cart-badge-count")
        clock.step(2)
        db.log_event(conn, PROJECT, "merge", db.get_task(
            conn, PROJECT, "login-rate-limit")["id"],
            {"branch": "pm/login-rate-limit", "base": "main",
             "merge_sha": "4f2c9e1a7b3d", "tests": {"returncode": 0}})
        comments.add_comment(conn, PROJECT, "invoice-pdf",
                             "Can you check the PDF layout on A4 and Letter?",
                             author="pm")
        comments.add_comment(conn, PROJECT, "tax-rules-eu",
                             "I need to know which VAT provider to use.",
                             author="worker")
        clock.step(1)

        # a second, small project
        db.upsert_project(conn, OTHER_PROJECT, goal="The shop's blog",
                          base="main")
        db.add_sprint(conn, OTHER_PROJECT, "Launch", goal="First posts")
        db.start_sprint(conn, OTHER_PROJECT, "Launch")
        for i, (slug, title) in enumerate((
                ("blog-theme", "Blog theme"), ("rss-feed", "RSS feed"),
                ("first-post", "Write the first post"))):
            db.add_task(conn, OTHER_PROJECT, slug, title, sprint="Launch",
                        priority=("P1", "P2", "P1")[i])
        db.update_task(conn, OTHER_PROJECT, "blog-theme", status="done")
    finally:
        db.now = real_now
    return {"project": PROJECT, "other": OTHER_PROJECT}


EXTRA_SPRINTS = (["Sprint %d" % n for n in range(5, 31)] +
                 ["Payments hardening", "Payments v2", "Holiday freeze",
                  "Mobile launch", "Search revamp", "Q1 cleanup"])


def seed_s10(conn):
    """``seed`` plus what Sprint 10's checks need: 32 more (planned)
    sprints, 36 in all, for the Sprint comboboxes; merges in three sprints
    and none, a QA bug, so the Inbox has every section and roll-ups."""
    from pmtool import comments, db
    facts = seed(conn)
    for n in EXTRA_SPRINTS:
        db.add_sprint(conn, PROJECT, n, goal="%s goal" % n)
    merged = ["s1-product-catalog", "s1-product-images", "s2-cart-api",
              "s2-cart-page", "s2-login", "checkout-address-form", "csv-export"]
    for i, slug in enumerate(merged):
        db.log_event(conn, PROJECT, "merge", db.get_task(conn, PROJECT, slug)["id"],
                     {"branch": "pm/" + slug, "base": "main",
                      "merge_sha": "%012x" % (0xabc000 + i),
                      "tests": {"returncode": 0}, "warnings": ["w"] if i == 3 else []})
    db.add_task(conn, PROJECT, "qa-bug-cart-total", "Cart total ignores the coupon",
                priority="P1", owner="pm", sprint="Sprint 3", labels=["qa", "bug"])
    db.add_task(conn, PROJECT, "no-sprint-merged", "Merged with no sprint",
                priority="P2", owner="worker")
    db.update_task(conn, PROJECT, "no-sprint-merged", status="done")
    db.log_event(conn, PROJECT, "merge", db.get_task(conn, PROJECT, "no-sprint-merged")["id"],
                 {"branch": "pm/no-sprint-merged", "base": "main", "merge_sha": "fff000111222",
                  "tests": {"returncode": 0}})
    comments.add_comment(conn, PROJECT, "refund-flow", "Refunds need a reason code.",
                         author="worker")
    facts["sprints"] = list(EXTRA_SPRINTS)
    return facts


# Sprint 11 (board-closed-leftovers, the tight header): long names.
LONG_PROJECT = "customer-self-service-portal-and-billing-migration"
LONG_SPRINT = "Sprint 12: payments hardening and the new onboarding flow"
LONG_CLOSED_SPRINT = "Sprint 11: the long closed sprint with a very long name"
LONG_SQUAD = "storefront-and-checkout-experience"


def seed_s11(conn):
    """``seed`` plus long names for Sprint 11's header checks: a project
    with a long name (its own closed, active and planned sprints with long
    names and a long squad), and in ``shop`` a planned sprint and a squad
    with long names."""
    from pmtool import db, squads
    facts = seed(conn)
    db.add_sprint(conn, PROJECT, LONG_SPRINT, goal="Long sprint name")
    squads.add_squad(conn, PROJECT, LONG_SQUAD, goal="Long squad name",
                     scope=["storefront/"])
    db.add_task(conn, PROJECT, "long-sprint-task", "A task in the long sprint",
                priority="P2", owner="pm", sprint=LONG_SPRINT, squad=LONG_SQUAD,
                labels=["ux"])
    db.upsert_project(conn, LONG_PROJECT, goal="A project with a long name",
                      base="main")
    for n in (LONG_CLOSED_SPRINT, LONG_SPRINT):
        db.add_sprint(conn, LONG_PROJECT, n, goal=n)
    squads.add_squad(conn, LONG_PROJECT, LONG_SQUAD, goal="Long squad")
    db.start_sprint(conn, LONG_PROJECT, LONG_CLOSED_SPRINT)
    db.add_task(conn, LONG_PROJECT, "closed-long-task", "Done in the closed long sprint",
                sprint=LONG_CLOSED_SPRINT, squad=LONG_SQUAD, priority="P1")
    db.update_task(conn, LONG_PROJECT, "closed-long-task", status="done")
    db.close_sprint(conn, LONG_PROJECT, LONG_CLOSED_SPRINT)
    db.start_sprint(conn, LONG_PROJECT, LONG_SPRINT)
    for i in range(3):
        db.add_task(conn, LONG_PROJECT, "long-task-%d" % i, "Long project task %d" % i,
                    sprint=LONG_SPRINT, squad=LONG_SQUAD, priority="P%d" % i)
    facts.update(long_project=LONG_PROJECT, long_sprint=LONG_SPRINT,
                 long_closed=LONG_CLOSED_SPRINT, long_squad=LONG_SQUAD)
    return facts


def add_counts(conn, waiting=0, triage=0, requests=0, project=PROJECT,
               sprint="Sprint 3"):
    """Grow the header's counts (Sprint 11, the touch header with two- and
    three-digit counts): ``waiting`` tasks in review owned by you (Needs
    you and the Inbox's Waiting on you), ``triage`` new triage items and
    ``requests`` open requests. Returns the slugs of the tasks added."""
    from pmtool import db, requests_store, triage as tri
    have = conn.execute("SELECT COUNT(*) FROM tasks WHERE project=? AND slug LIKE 'qa-wait-%'",
                        (project,)).fetchone()[0]
    slugs = []
    for i in range(have, have + waiting):
        slug = "qa-wait-%03d" % i
        db.add_task(conn, project, slug, "Review waiting %d" % i, priority="P2",
                    owner="you", sprint=sprint)
        db.update_task(conn, project, slug, status="in_progress")
        db.update_task(conn, project, slug, status="review")
        slugs.append(slug)
    for i in range(triage):
        tri.add_item(conn, project, "Finding %d" % i, "Seen while testing %d" % i,
                     source="worker")
    for i in range(requests):
        # a failed assistant run: the Requests button counts it (phase
        # "failed"); no assistant is started
        r = requests_store.add_request(conn, project, "Please look at thing %d" % i)
        requests_store.add_message(conn, project, r["id"], json.dumps(
            {"kind": "failed", "error": "QA: no assistant here"}), "assistant")
    return slugs


# ---------------------------------------------------------------- page JS

# Installed in every document: small helpers the checks call.
PAGE_JS = r"""
window.__qaErrors = [];
window.addEventListener('error', function (e) {
  window.__qaErrors.push(String(e.message || e) + ' @ ' + (e.filename || '') + ':' + (e.lineno || ''));
});
window.addEventListener('unhandledrejection', function (e) {
  window.__qaErrors.push('unhandled rejection: ' + String(e.reason && (e.reason.stack || e.reason.message) || e.reason));
});
window.__qa = (function () {
  var cv = document.createElement('canvas'); cv.width = cv.height = 1;
  var cx = cv.getContext('2d', { willReadFrequently: true });
  function rgba(c) {
    if (!c || c === 'transparent') return [0, 0, 0, 0];
    cx.clearRect(0, 0, 1, 1); cx.fillStyle = '#000'; cx.fillStyle = c;
    cx.fillRect(0, 0, 1, 1);
    var d = cx.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  }
  function lum(c) {
    var a = c.slice(0, 3).map(function (v) {
      v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * a[0] + 0.7152 * a[1] + 0.0722 * a[2];
  }
  function blend(top, under) {
    var a = top[3];
    return [top[0] * a + under[0] * (1 - a), top[1] * a + under[1] * (1 - a),
            top[2] * a + under[2] * (1 - a), 1];
  }
  function shown(n) {
    if (!n || !n.getClientRects || !n.getClientRects().length) return false;
    var s = getComputedStyle(n);
    if (s.visibility === 'hidden' || s.display === 'none') return false;
    var r = n.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) return false;
    // .sr-only / clipped
    if (s.clip === 'rect(0px, 0px, 0px, 0px)' || s.clipPath === 'inset(50%)') return false;
    for (var p = n; p && p.nodeType === 1; p = p.parentElement) {
      if (p.hidden) return false;
      var ps = getComputedStyle(p);
      if (ps.opacity === '0') return false;
      if (p.classList && p.classList.contains('sr-only')) return false;
    }
    return true;
  }
  function bgOf(n) {
    var stack = [];
    for (var p = n; p && p.nodeType === 1; p = p.parentElement) {
      var s = getComputedStyle(p);
      if (s.backgroundImage && s.backgroundImage !== 'none') return null;
      var c = rgba(s.backgroundColor);
      if (c[3] > 0) { stack.push(c); if (c[3] >= 0.999) break; }
      if (p.tagName === 'DIALOG' && p.open) { /* top layer */ }
    }
    var base = [255, 255, 255, 1];
    if (!stack.length || stack[stack.length - 1][3] < 0.999) {
      base = rgba(getComputedStyle(document.documentElement).backgroundColor);
      if (base[3] < 0.999) base = rgba(getComputedStyle(document.body).backgroundColor);
      if (base[3] < 0.999) base = matchMedia('(prefers-color-scheme: dark)').matches ? [0, 0, 0, 1] : [255, 255, 255, 1];
    }
    var out = base;
    for (var i = stack.length - 1; i >= 0; i--) out = blend(stack[i], out);
    return out;
  }
  function ownText(n) {
    var t = '';
    n.childNodes.forEach(function (c) { if (c.nodeType === 3) t += c.textContent; });
    return t.trim();
  }
  function label(n) {
    var s = n.tagName.toLowerCase();
    if (n.id) s += '#' + n.id;
    if (n.className && typeof n.className === 'string') s += '.' + n.className.trim().split(/\s+/).slice(0, 2).join('.');
    return s;
  }
  function inViewport(r) {
    return r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth;
  }
  function contrast(rootSel) {
    var root = rootSel ? document.querySelector(rootSel) : document.body;
    if (!root) return [];
    var out = [], seen = 0;
    var all = root.querySelectorAll('*');
    for (var i = 0; i < all.length && seen < 4000; i++) {
      var n = all[i];
      var t = ownText(n);
      if (!t || /^[×✓—–·▾↑↓+|/]$/.test(t)) continue;
      if (n.closest('svg, [aria-hidden="true"] .sr-only, option, select, textarea, input')) continue;
      if (!shown(n)) continue;
      var r = n.getBoundingClientRect();
      if (!inViewport(r)) continue;
      if (n.closest('[disabled], [aria-disabled="true"]')) continue;
      // the label of a disabled control (WCAG 1.4.3 exempts inactive UI)
      var lab = n.closest('label');
      if (lab && lab.querySelector('input:disabled, select:disabled, textarea:disabled')) continue;
      // under an open modal dialog only the dialog counts
      var modal = document.querySelector('dialog[open]');
      if (modal && !modal.contains(n)) continue;
      seen++;
      var s = getComputedStyle(n);
      var fg = rgba(s.color);
      var op = 1;
      for (var p = n; p && p.nodeType === 1; p = p.parentElement) op *= parseFloat(getComputedStyle(p).opacity);
      var bg = bgOf(n);
      if (!bg) continue;
      fg = blend([fg[0], fg[1], fg[2], fg[3] * op], bg);
      var l1 = lum(fg), l2 = lum(bg);
      var ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
      var size = parseFloat(s.fontSize), bold = parseInt(s.fontWeight, 10) >= 700;
      var need = (size >= 24 || (bold && size >= 18.66)) ? 3 : 4.5;
      if (ratio + 0.01 < need) out.push({ el: label(n), text: t.slice(0, 40), ratio: Math.round(ratio * 100) / 100, need: need });
    }
    return out;
  }
  function overflow() {
    var de = document.documentElement, w = innerWidth;
    var res = { page: Math.max(de.scrollWidth, document.body.scrollWidth), width: w, offenders: [] };
    if (res.page <= w + 1) return res;
    var all = document.body.querySelectorAll('*');
    for (var i = 0; i < all.length; i++) {
      var n = all[i];
      if (!shown(n)) continue;
      var r = n.getBoundingClientRect();
      if (r.right <= w + 1) continue;
      // inside a horizontally scrolling box: fine
      var sc = false;
      for (var p = n.parentElement; p && p !== document.body; p = p.parentElement) {
        var ox = getComputedStyle(p).overflowX;
        if (ox === 'auto' || ox === 'scroll' || ox === 'hidden' || ox === 'clip') { sc = true; break; }
      }
      if (!sc) res.offenders.push(label(n) + ' right=' + Math.round(r.right));
      if (res.offenders.length > 8) break;
    }
    return res;
  }
  function rows(sel) {
    var bar = document.querySelector(sel);
    if (!bar) return null;
    var tops = [];
    Array.prototype.forEach.call(bar.children, function (c) {
      if (!shown(c)) return;
      var r = c.getBoundingClientRect();
      if (r.width < 2) return;
      var mid = (r.top + r.bottom) / 2;
      if (!tops.some(function (t) { return Math.abs(t - mid) < 12; })) tops.push(mid);
    });
    return { rows: tops.length, height: Math.round(bar.getBoundingClientRect().height) };
  }
  function outside(sel) {
    var out = [];
    document.querySelectorAll(sel).forEach(function (n) {
      if (!shown(n)) return;
      var r = n.getBoundingClientRect();
      if (r.left < -1 || r.top < -1 || r.right > innerWidth + 1 || r.bottom > innerHeight + 1) {
        out.push(label(n) + ' ' + [r.left, r.top, r.right, r.bottom].map(Math.round).join(','));
      }
    });
    return out;
  }
  function clipped(rootSel) {
    var root = document.querySelector(rootSel || 'body');
    var out = [];
    if (!root) return out;
    root.querySelectorAll('button, a, .chip, .pri, label, h1, h2, h3, .label-chip, .count, span').forEach(function (n) {
      if (!shown(n) || !ownText(n)) return;
      var s = getComputedStyle(n);
      if (s.overflow === 'visible' && s.overflowX === 'visible') return;
      if (s.textOverflow === 'ellipsis') return; // deliberate truncation
      if (n.scrollWidth > n.clientWidth + 1 && n.clientWidth > 0) out.push(label(n) + ' "' + ownText(n).slice(0, 30) + '" ' + n.scrollWidth + '>' + n.clientWidth);
    });
    return out.slice(0, 10);
  }
  function overlaps(sel) {
    // pairs of visible siblings in `sel` whose boxes intersect
    var bar = document.querySelector(sel), out = [];
    if (!bar) return out;
    var kids = Array.prototype.filter.call(bar.children, shown);
    for (var i = 0; i < kids.length; i++) for (var j = i + 1; j < kids.length; j++) {
      var a = kids[i].getBoundingClientRect(), b = kids[j].getBoundingClientRect();
      var w = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      var h = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (w > 2 && h > 2) out.push(label(kids[i]) + ' x ' + label(kids[j]));
    }
    return out;
  }
  function rect(sel) {
    var n = typeof sel === 'string' ? document.querySelector(sel) : sel;
    if (!n || !shown(n)) return null;
    var r = n.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + r.height / 2, left: r.left, top: r.top, right: r.right, bottom: r.bottom, w: r.width, h: r.height };
  }
  return { contrast: contrast, overflow: overflow, rows: rows, outside: outside, clipped: clipped,
           overlaps: overlaps, rect: rect, shown: shown, rgba: rgba };
})();
"""


# ---------------------------------------------------------------- the board

class Board:
    """A seeded temp DB + BoardServer + headless Chrome. Use as a context
    manager. ``offline=True`` points PM_CLAUDE_BIN at a missing file (the
    assistant can't start); otherwise at the fake assistant."""

    def __init__(self, offline=False, shots=None, seed_fn=None):
        self.offline = offline
        self.shots = pathlib.Path(shots) if shots else None
        self.seed_fn = seed_fn or seed
        self._stack = contextlib.ExitStack()
        self._env_before = {}
        self.cdp = None
        self.width = None
        self.theme = None

    # ---- lifecycle

    def __enter__(self):
        try:
            self.start()
        except BaseException:
            self.stop()
            raise
        return self

    def __exit__(self, *exc):
        self.stop()

    def _setenv(self, k, v):
        if k not in self._env_before:
            self._env_before[k] = os.environ.get(k)
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v

    def start(self):
        chrome_bin = chrome_path()
        if chrome_bin is None:
            raise QAError(bs.chrome_missing_message())
        st = self._stack
        self.tmp = pathlib.Path(st.enter_context(
            tempfile.TemporaryDirectory(prefix="pm-board-qa-")))
        if self.shots is None:
            self.shots = self.tmp / "shots"
        self.shots.mkdir(parents=True, exist_ok=True)
        self.db_path = self.tmp / "board.db"
        # Never the real store: before pmtool opens anything.
        self._setenv("PM_DB", str(self.db_path))
        self._setenv("PM_HOME", str(self.tmp / "home"))
        self._setenv("PM_NO_PLUGINS", None)
        (self.tmp / "home").mkdir()
        bindir = self.tmp / "bin"
        bindir.mkdir()
        if self.offline:
            self._setenv("PM_CLAUDE_BIN", str(bindir / "no-such-claude"))
        else:
            fake = bindir / "claude"
            shutil.copyfile(ROOT / "tests" / "fake_assistant.py", fake)
            fake.chmod(fake.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP)
            self._setenv("PM_CLAUDE_BIN", str(fake))
        from pmtool import db, server
        from pmtool.plugins import boot
        assert os.path.realpath(str(db.db_path())) == os.path.realpath(
            str(self.db_path)), "PM_DB is not the temp DB"
        conn = db.connect(self.db_path)
        try:
            self.facts = self.seed_fn(conn)
        finally:
            conn.close()

        srv = server.BoardServer("127.0.0.1", 0, db_path=self.db_path)
        srv.quiet = True
        srv.repo_hint = str(self.tmp)
        boot.reset()
        boot.mount_server(srv)
        st.callback(boot.reset)
        st.callback(srv.server_close)
        t = threading.Thread(target=srv.serve_forever, args=(0.05,),
                             daemon=True)
        t.start()
        st.callback(t.join, 5)
        st.callback(srv.shutdown)
        self.srv = srv
        self.url = srv.url

        profile = self.tmp / "chrome-profile"
        profile.mkdir()
        chrome = bs.Chrome(chrome_bin, profile)
        st.callback(chrome.close)
        chrome.wait_port()
        ws = bs.WebSocket(chrome.page_ws_url())
        st.callback(ws.close)
        self.cdp = EventCDP(ws)
        self.cdp.call("Page.enable")
        self.cdp.call("Runtime.enable")
        self.cdp.call("Page.addScriptToEvaluateOnNewDocument", source=PAGE_JS)
        # Headless pages can turn "hidden", which pauses the board's polling.
        with contextlib.suppress(bs.ShotError):
            self.cdp.call("Emulation.setFocusEmulationEnabled", enabled=True)
        with contextlib.suppress(bs.ShotError):
            self.cdp.call("Page.bringToFront")
        with contextlib.suppress(bs.ShotError):
            self.cdp.call("Browser.grantPermissions", origin=self.url.rstrip("/"),
                          permissions=["clipboardReadWrite",
                                       "clipboardSanitizedWrite"])

    def stop(self):
        try:
            self._stack.close()
        finally:
            for k, v in self._env_before.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            self._env_before = {}

    # ---- page

    def viewport(self, width, theme="light", touch=None, height=None):
        w, h, scale, mobile = VIEWPORTS.get(width, (width, 900, 1, False))
        if height:
            h = height
        touch = mobile if touch is None else touch
        self.cdp.call("Emulation.setDeviceMetricsOverride", width=w, height=h,
                      deviceScaleFactor=scale, mobile=mobile)
        self.cdp.call("Emulation.setTouchEmulationEnabled", enabled=bool(touch),
                      maxTouchPoints=5 if touch else 1)
        self.cdp.call("Emulation.setEmulatedMedia", features=[
            {"name": "prefers-color-scheme", "value": theme},
            {"name": "prefers-reduced-motion", "value": "reduce"}])
        self.width, self.theme, self.touch = width, theme, bool(touch)

    def open(self, path="/", width=None, theme=None, touch=None, project=PROJECT,
             clear=False, height=None):
        if width is not None or theme is not None or touch is not None:
            self.viewport(width or self.width or 1440, theme or self.theme or
                          "light", touch, height)
        if clear:
            # Server-side board state too (display options are per project
            # in the prefs table): every surface starts from the defaults.
            # Leave the page first: it flushes a pending prefs save on exit.
            self.cdp.navigate("about:blank")
            time.sleep(0.4)
            self.execute("DELETE FROM prefs")
            self.cdp.navigate(self.url)
            bs.wait_rendered(self.cdp)
            self.js("localStorage.clear(); sessionStorage.clear(); true")
        url = bs.page_url(self.url, path, project)
        with contextlib.suppress(bs.ShotError):
            self.cdp.call("Page.bringToFront")
        self.cdp.navigate(url)
        bs.wait_rendered(self.cdp)
        if self.js("document.hidden"):
            raise QAError("the page is hidden (polling paused)")
        self.wait("document.querySelector('#live') && "
                  "document.querySelector('#live').dataset.state !== 'connecting'",
                  timeout=10, quiet=True)
        self.settle()

    def reload(self):
        self.cdp.call("Page.reload", ignoreCache=True)
        bs.wait_rendered(self.cdp)
        self.settle()

    def settle(self, t=0.35):
        time.sleep(t)

    def js(self, expr):
        try:
            return self.cdp.evaluate(expr)
        except bs.ShotError as e:
            raise QAError("%s\n--- in: %s" % (e, expr[:300]))

    def wait(self, cond, timeout=8.0, quiet=False):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if self.js("!!(%s)" % cond):
                    return True
            except QAError:
                pass
            time.sleep(0.1)
        if quiet:
            return False
        raise QAError("timed out waiting for: %s" % cond)

    def active(self):
        """Description of document.activeElement."""
        return self.js("""(function(){var a=document.activeElement;if(!a)return null;
          return {tag:a.tagName, id:a.id, cls:a.className, text:(a.textContent||'').trim().slice(0,60),
                  dataId:a.dataset?a.dataset.id||null:null, role:a.getAttribute('role')};})()""")

    # ---- input

    def key(self, key, *mods, repeat=False):
        self.key_down(key, *mods, repeat=repeat)
        self.key_up(key, *mods)
        time.sleep(0.05)

    def _key_event(self, key, mods):
        m = 0
        for x in mods:
            m |= MODS[x]
        if key in SPECIAL:
            code, vk, text = SPECIAL[key]
        elif len(key) == 1:
            ch = key
            if ch.isalpha():
                code, vk = "Key" + ch.upper(), ord(ch.upper())
                if "shift" in mods:
                    ch = ch.upper()
            elif ch.isdigit():
                code, vk = "Digit" + ch, ord(ch)
            else:
                code, vk = "", ord(ch)
            text = ch
            key = ch
        else:
            raise QAError("unknown key %r" % key)
        if m & (MODS["ctrl"] | MODS["meta"] | MODS["alt"]):
            text = None
        return key, code, vk, text, m

    def key_down(self, key, *mods, repeat=False):
        """Press ``key`` without letting go (Sprint 11: holding Space for
        the card peek); ``key_up`` releases it."""
        key, code, vk, text, m = self._key_event(key, mods)
        down = {"type": "keyDown" if text else "rawKeyDown", "key": key,
                "code": code, "windowsVirtualKeyCode": vk,
                "nativeVirtualKeyCode": vk, "modifiers": m,
                "autoRepeat": repeat}
        if text:
            down["text"] = text
            down["unmodifiedText"] = text.lower()
        self.cdp.call("Input.dispatchKeyEvent", **down)

    def key_up(self, key, *mods):
        key, code, vk, text, m = self._key_event(key, mods)
        self.cdp.call("Input.dispatchKeyEvent", type="keyUp", key=key,
                      code=code, windowsVirtualKeyCode=vk,
                      nativeVirtualKeyCode=vk, modifiers=m)

    def hold(self, key, seconds, during=None):
        """Hold ``key`` for ``seconds`` (sending a key repeat every 0.1 s
        as a keyboard does), call ``during()`` while it is down, release.
        Returns what ``during`` returned."""
        self.key_down(key)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            time.sleep(0.1)
            self.key_down(key, repeat=True)
        got = during() if during else None
        self.key_up(key)
        time.sleep(0.1)
        return got

    def keys(self, *seq):
        for k in seq:
            if isinstance(k, (tuple, list)):
                self.key(k[0], *k[1:])
            else:
                self.key(k)

    def type(self, text):
        self.cdp.call("Input.insertText", text=text)
        time.sleep(0.05)

    def rect(self, sel):
        return self.js("__qa.rect(%s)" % json.dumps(sel))

    def mouse(self, x, y, button="left", kind="click", mods=0):
        self.cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y,
                      modifiers=mods)
        if kind == "move":
            return
        bits = {"left": 1, "right": 2, "middle": 4}[button]
        self.cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=x,
                      y=y, button=button, buttons=bits, clickCount=1,
                      modifiers=mods)
        self.cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=x,
                      y=y, button=button, buttons=0, clickCount=1,
                      modifiers=mods)
        time.sleep(0.08)

    def into_view(self, sel):
        """Scroll ``sel`` into the window when it is outside it."""
        self.js("(function(){var n=document.querySelector(%s);if(!n)return;"
                "var r=n.getBoundingClientRect();"
                "if(r.top<0||r.bottom>innerHeight||r.left<0||r.right>innerWidth)"
                "n.scrollIntoView({block:'center',inline:'nearest'});})()"
                % json.dumps(sel))

    def click(self, sel, button="left", mods=(), offset=None):
        self.into_view(sel)
        r = self.rect(sel)
        if not r:
            raise QAError("nothing visible to click: %s" % sel)
        m = 0
        for x in mods:
            m |= MODS[x]
        x, y = (r["x"], r["y"]) if not offset else (r["left"] + offset[0],
                                                     r["top"] + offset[1])
        self.mouse(x, y, button, mods=m)

    def hover(self, sel):
        r = self.rect(sel)
        if not r:
            raise QAError("nothing visible to hover: %s" % sel)
        self.mouse(r["x"], r["y"], kind="move")

    def drag(self, src, to, steps=8, end="drop", before_end=None):
        """A real HTML5 drag, as a user makes it: press the mouse on
        ``src`` (a selector, or an (x, y) point), move in ``steps`` steps
        to ``to`` (a point, or a list of points visited in turn) with the
        button held, then ``end``: "drop" releases over the last point,
        "escape" presses Escape and cancels, "none" leaves it.

        Chrome starts the drag itself (dragstart in the page, its own drag
        data); with Input.setInterceptDrags the drag is handed back to us
        as Input.dragIntercepted instead of an OS drag loop (which headless
        has none of), and the rest of the gesture is replayed with
        Input.dispatchDragEvent (dragEnter/dragOver/drop or dragCancel)
        carrying that data. ``before_end()`` runs while the card is held
        over the last point. Returns what happened: {"started": bool,
        "data": the intercepted drag data}."""
        if isinstance(src, str):
            self.into_view(src)
            # the grip only fades in under the pointer: hover its card first
            card = self.js("(function(){var n=document.querySelector(%s);var c=n&&n.closest('.card');"
                           "if(!c)return null;var r=c.getBoundingClientRect();"
                           "return [r.left+r.width/2,r.top+r.height/2]})()" % json.dumps(src))
            if card:
                self.mouse(card[0], card[1], kind="move")
                time.sleep(0.25)
            # (its box: the grip fades in with a transition, so __qa.shown
            # may still see opacity 0; the pointer hits it either way)
            r = self.js("(function(){var n=document.querySelector(%s);if(!n)return null;"
                        "var r=n.getBoundingClientRect();if(r.width<1||r.height<1)return null;"
                        "return {x:r.left+r.width/2,y:r.top+r.height/2}})()" % json.dumps(src))
            if not r:
                raise QAError("nothing visible to drag: %s" % src)
            sx, sy = r["x"], r["y"]
        else:
            sx, sy = src
        if callable(to):  # worked out once the source is in view
            to = to()
        path = [to] if isinstance(to[0], (int, float)) else list(to)
        cdp = self.cdp
        cdp.take("Input.dragIntercepted")
        cdp.call("Input.setInterceptDrags", enabled=True)
        try:
            cdp.call("Input.dispatchMouseEvent", type="mouseMoved", x=sx, y=sy)
            cdp.call("Input.dispatchMouseEvent", type="mousePressed", x=sx, y=sy,
                     button="left", buttons=1, clickCount=1)
            data = None
            px, py = sx, sy
            # a few px first: the drag threshold, then on to the target
            for i, (tx, ty) in enumerate(path):
                for k in range(1, steps + 1):
                    x = px + (tx - px) * k / steps
                    y = py + (ty - py) * k / steps
                    if data is None:
                        cdp.call("Input.dispatchMouseEvent", type="mouseMoved",
                                 x=x, y=y, button="left", buttons=1)
                        got = cdp.wait_event("Input.dragIntercepted", 0.05)
                        if got is not None:
                            data = got["data"]
                            cdp.call("Input.dispatchDragEvent", type="dragEnter",
                                     x=x, y=y, data=data)
                    else:
                        cdp.call("Input.dispatchDragEvent", type="dragOver",
                                 x=x, y=y, data=data)
                    time.sleep(0.02)
                px, py = tx, ty
            if data is None:
                data = (cdp.wait_event("Input.dragIntercepted", 1.0) or {}).get("data")
                if data is not None:
                    cdp.call("Input.dispatchDragEvent", type="dragEnter",
                             x=px, y=py, data=data)
                    cdp.call("Input.dispatchDragEvent", type="dragOver",
                             x=px, y=py, data=data)
            if data is not None:
                # Hold still over the target a moment, as a hand does: the
                # page handles dragover per frame, so the last one it saw
                # may be from a step before.
                for _ in range(3):
                    time.sleep(0.06)
                    cdp.call("Input.dispatchDragEvent", type="dragOver", x=px, y=py,
                             data=data)
                time.sleep(0.1)
                if before_end:  # e.g. a screenshot of the insertion line
                    before_end()
                if end == "drop":
                    cdp.call("Input.dispatchDragEvent", type="drop", x=px, y=py,
                             data=data)
                elif end == "escape":
                    self.key("Escape")
                    cdp.call("Input.dispatchDragEvent", type="dragCancel",
                             x=px, y=py, data=data)
            cdp.call("Input.dispatchMouseEvent", type="mouseReleased", x=px,
                     y=py, button="left", buttons=0, clickCount=1)
        finally:
            cdp.call("Input.setInterceptDrags", enabled=False)
        time.sleep(0.15)
        return {"started": data is not None, "data": data}

    def handle_sel(self, slug, project=PROJECT):
        return self.card_sel(slug, project, part=".drag-handle")

    def lane_ids(self, status):
        """Task slugs of the cards in lane ``status``, top to bottom."""
        return self.js("Array.from(document.querySelectorAll('#board .lane[data-status=\"%s\"] .card'))"
                       ".map(c=>c.dataset.id.split('--').slice(1).join('--'))" % status)

    def card_point(self, slug, where="top"):
        """A point over a card: a few px inside its top or bottom edge."""
        r = self.js("(function(){var c=document.querySelector('.card[data-id=\"%s\"]');"
                    "if(!c)return null;var r=c.getBoundingClientRect();"
                    "return {x:r.left+r.width/2,top:r.top,bottom:r.bottom}})()" % self.tid(slug))
        if not r:
            raise QAError("no card for %s" % slug)
        return (r["x"], r["top"] + 6 if where == "top" else r["bottom"] - 6)

    def set_order(self, order):
        """Display options > Order by (as the popover's select does)."""
        self.js("document.activeElement && document.activeElement.blur(); true")
        self.key("V", "shift")
        self.wait("!document.getElementById('display-pop').hidden")
        self.js("var s=document.getElementById('display-order');s.value=%s;"
                "s.dispatchEvent(new Event('change',{bubbles:true}));true" % json.dumps(order))
        self.key("Escape")
        self.settle(0.3)

    def db_order(self, status, sprint="Sprint 3"):
        """Slugs of a status, by tasks.rank (the manual order)."""
        return [r["slug"] for r in self.sql(
            "SELECT slug FROM tasks WHERE project=? AND status=? AND sprint IS ? "
            "ORDER BY rank, created", (PROJECT, status, sprint))]

    # ---- board helpers

    @staticmethod
    def tid(slug, project=PROJECT):
        return "%s--%s" % (project, slug)

    def card_sel(self, slug, project=PROJECT, part=".card-title"):
        return '.card[data-id="%s"] %s' % (self.tid(slug, project), part)

    def focus_card(self, slug):
        """Focus a card's title (keyboard focus; same as arrowing to it)."""
        ok = self.js("(function(){var n=document.querySelector(%s);if(!n)return false;"
                     "n.scrollIntoView({block:'center'});n.focus();return document.activeElement===n;})()"
                     % json.dumps(self.card_sel(slug)))
        if not ok:
            raise QAError("can't focus the card of %s" % slug)

    def card_lane(self, slug):
        return self.js("(function(){var c=document.querySelector('.card[data-id=\"%s\"]');"
                       "if(!c)return null;var l=c.closest('[data-status]');return l?l.dataset.status:null;})()"
                       % self.tid(slug))

    def text(self, sel):
        return self.js("(function(){var n=document.querySelector(%s);return n?n.textContent.trim():null;})()"
                       % json.dumps(sel))

    def visible(self, sel):
        return bool(self.js("__qa.shown(document.querySelector(%s))" % json.dumps(sel)))

    def announcer(self):
        time.sleep(0.15)
        return self.text("#announcer")

    # ---- store

    def conn(self):
        from pmtool import db
        return db.connect(self.db_path)

    def task(self, slug, project=PROJECT):
        from pmtool import db
        c = self.conn()
        try:
            return db.get_task(c, project, slug)
        finally:
            c.close()

    def sql(self, q, args=()):
        c = self.conn()
        try:
            return [dict(r) for r in c.execute(q, args).fetchall()]
        finally:
            c.close()

    def execute(self, q, args=()):
        c = self.conn()
        try:
            c.execute(q, args)
            c.commit()
        finally:
            c.close()

    def update(self, slug, **fields):
        from pmtool import db
        c = self.conn()
        try:
            return db.update_task(c, PROJECT, slug, **fields)
        finally:
            c.close()

    def api(self, method, path, body=None, token=True):
        """A request to our in-process server. Writes under /api/ carry the
        page token (``X-PM-Token``, Sprint 12) unless ``token=False``."""
        conn = http.client.HTTPConnection("127.0.0.1", self.srv.port, timeout=10)
        try:
            data = json.dumps(body).encode() if body is not None else None
            headers = {"Content-Type": "application/json",
                       "Origin": self.url.rstrip("/")} if data else {}
            if token and method.upper() != "GET" and path.startswith("/api/"):
                headers["X-PM-Token"] = self.srv.write_token
            conn.request(method, path, body=data, headers=headers)
            r = conn.getresponse()
            raw = r.read()
            return r.status, (json.loads(raw) if raw else None)
        finally:
            conn.close()

    # ---- evidence

    def shot(self, name):
        data = self.cdp.call("Page.captureScreenshot", format="png",
                             fromSurface=True)["data"]
        p = self.shots / ("%s.png" % name)
        p.write_bytes(base64.b64decode(data))
        return p

    def layout(self, overlay=None, header=True, contrast_root=None):
        """Layout problems on the page as it is now: a list of strings."""
        out = []
        o = self.js("__qa.overflow()")
        if o["page"] > o["width"] + 1:
            out.append("page overflows: %dpx wide at %dpx (%s)" % (
                o["page"], o["width"], "; ".join(o["offenders"][:4])))
        if header and self.width and self.width >= 1024:
            r = self.js("__qa.rows('header.top .bar')")
            if r and r["rows"] > 1:
                out.append("header wraps onto %d rows" % r["rows"])
        if header:
            ov = self.js("__qa.overlaps('header.top .bar')")
            if ov:
                out.append("header items overlap: " + "; ".join(ov[:3]))
        if overlay:
            off = self.js("__qa.outside(%s)" % json.dumps(overlay))
            if off:
                out.append("outside the window: " + "; ".join(off[:3]))
        cl = self.js("__qa.clipped('header.top')") if header else []
        if cl:
            out.append("clipped text in header: " + "; ".join(cl[:3]))
        # Sprint 11: no ResizeObserver notice is ignored any more (triage
        # #37, fixed in 1943a81, resizeobserver-loop-warning): every window
        # error counts.
        errs = list(self.js("window.__qaErrors || []"))
        if errs:
            out.append("page errors: " + "; ".join(errs[:3]))
        bad = self.js("__qa.contrast(%s)" % json.dumps(contrast_root))
        if bad:
            out.append("low contrast: " + "; ".join(
                "%s %r %.2f<%g" % (b["el"], b["text"], b["ratio"], b["need"])
                for b in bad[:4]) + (" (+%d)" % (len(bad) - 4) if len(bad) > 4 else ""))
        return out


# ---------------------------------------------------------------- sweep

def _esc_all(b):
    for _ in range(3):
        b.key("Escape")
    b.settle(0.2)


def _surface_board(b):
    b.open("/")
    b.wait("document.querySelector('.card')")
    if b.width >= 1024:
        b.wait("!document.getElementById('burnup').hidden", quiet=True)
    return None


def _surface_detail(b):
    b.open("/")
    b.click(b.card_sel("checkout-redesign"))
    b.wait("document.getElementById('detail').open")
    b.wait("document.querySelector('#detail-rel')", quiet=True)
    b.settle(0.4)
    return "#detail"


def _surface_cmdk(b):
    b.open("/")
    b.focus_card("payment-retry")
    b.key("k", "ctrl")
    b.wait("document.getElementById('cmdk').open")
    b.settle(0.2)
    return "#cmdk .cmdk"


def _surface_quick(b):
    b.open("/")
    if b.width < 641:
        b.click('.lane-tab[data-status="in_progress"]')
        b.settle(0.5)
    b.focus_card("order-history-page")
    b.key("F10", "shift")
    b.wait("!document.getElementById('quick-menu').hidden")
    return "#quick-menu"


def _surface_ask(b):
    b.open("/")
    b.js("document.activeElement && document.activeElement.blur(); true")
    b.key("c")
    b.wait("document.getElementById('ask') && document.getElementById('ask').open")
    b.type("Add dark mode to the order history page")
    return "#ask"


def _surface_create(b):
    b.open("/")
    if b.width < 641:
        b.click('.lane-tab[data-status="backlog"]')
        b.settle(0.5)
    b.click('.lane[data-status="backlog"] .lane-add')
    b.wait("document.getElementById('create').open")
    b.type("Add a size guide to product pages")
    return "#create"  # the dialog (its form scrolls inside it on phones)


def _surface_display(b):
    b.open("/")
    b.js("document.activeElement && document.activeElement.blur(); true")
    b.key("V", "shift")
    b.wait("!document.getElementById('display-pop').hidden")
    return "#display-pop"


def _surface_views(b):
    b.open("/")
    b.js("document.activeElement && document.activeElement.blur(); true")
    b.key("v")
    b.wait("!document.getElementById('views-pop').hidden")
    return "#views-pop"


def _surface_grouped(b):
    b.open("/")
    b.js("document.activeElement && document.activeElement.blur(); true")
    b.key("V", "shift")
    b.wait("!document.getElementById('display-pop').hidden")
    b.js("var s=document.getElementById('display-group');s.value='priority';"
         "s.dispatchEvent(new Event('change',{bubbles:true}));true")
    b.key("Escape")
    b.wait("document.querySelector('.swimlane')")
    b.settle(0.3)
    return None


def _surface_list(b):
    b.open("/")
    b.js("document.activeElement && document.activeElement.blur(); true")
    b.key("b", "ctrl")
    b.settle(0.5)
    return None


def _surface_inbox(b):
    b.open("/inbox")
    b.wait("document.querySelector('.inbox-row')")
    return None


def _surface_bulk(b):
    b.open("/")
    if b.width < 641:
        b.click('.lane-tab[data-status="in_progress"]')
        b.settle(0.5)
    b.focus_card("payment-retry")
    b.key("x")
    b.focus_card("order-history-page")
    b.key("x")
    b.wait("!document.getElementById('bulk-bar').hidden")
    b.click('#bulk-bar .bulk-act[data-kind="priority"]')
    b.wait("!document.getElementById('bulk-menu').hidden")
    return "#bulk-bar, #bulk-menu"


def _surface_toast(b):
    b.open("/")
    if b.width < 641:
        b.click('.lane-tab[data-status="backlog"]')
        b.settle(0.5)
    b.focus_card("newsletter-signup")
    b.key("p")
    b.wait("!document.getElementById('quick-menu').hidden")
    # a value it doesn't have yet (the sweep runs this once per width/theme)
    b.key("3" if b.task("newsletter-signup")["priority"] == "P0" else "1")
    b.wait("!document.getElementById('undo-toast').hidden")
    b.settle(0.3)
    return "#undo-toast"


def _surface_closed(b):
    b.open("/")
    b.js("var x=document.getElementById('closed-toggle');"
         "if(x && x.offsetParent){x.click();} else {var s=document.getElementById('closed-note-show'); if(s) s.click();} true")
    b.settle(0.3)
    b.js("var s=document.getElementById('sprint');s.value='s:Sprint 1';"
         "s.dispatchEvent(new Event('change',{bubbles:true}));true")
    b.settle(0.6)
    return None


def _surface_peek(b):
    # board-peek (Sprint 11): Space held on a focused card. Not offered on
    # phones/touch: there the card is focused and nothing shows.
    b.open("/")
    if b.width < 641:
        b.click('.lane-tab[data-status="review"]')
        b.settle(0.5)
    b.focus_card("shipping-rates-api")
    b.key_down(" ")
    b.wait("(function(){var p=document.getElementById('card-peek');return p&&!p.hidden})()",
           timeout=2, quiet=True)
    b.settle(0.3)
    return "#card-peek"


def _surface_squads(b):
    # board-closed-leftovers: no Sprint picker / Show closed on /squads
    b.open("/squads")
    b.settle(0.5)
    if b.width < 641:
        b.click("#filters-toggle")
        b.settle(0.3)
    return None


def _surface_all_projects(b):
    # board-closed-leftovers: All projects hides closed sprints' tasks
    b.open("/")
    b.js("var s=document.getElementById('project');s.value='';"
         "s.dispatchEvent(new Event('change',{bubbles:true}));true")
    b.wait("document.querySelectorAll('#board .card').length > 3", quiet=True)
    b.settle(0.5)
    if b.width < 641:
        b.click("#filters-toggle")
        b.settle(0.3)
    return None


def _surface_long_names(b):
    # board-closed-leftovers (3): long project/squad/sprint names in the
    # header (seed_s11's long project; its active sprint has a long name)
    b.open("/", project=LONG_PROJECT)
    b.wait("document.querySelector('#board .card')", quiet=True)
    b.settle(0.4)
    if b.width < 641:
        b.click("#filters-toggle")
        b.settle(0.3)
    return None


SURFACES_S11 = [
    ("peek", "Card peek (Space held)", _surface_peek),
    ("squads", "Squads page header", _surface_squads),
    ("all-projects", "All projects (closed sprints hidden)", _surface_all_projects),
    ("long-names", "Header with long project/sprint/squad names", _surface_long_names),
]

SURFACES = [
    ("board", "Board (lanes, cards, sprint strip, burn-up)", _surface_board),
    ("closed-sprint", "Board showing a closed sprint (Show closed on)", _surface_closed),
    ("detail", "Detail sheet of a parent task (relations)", _surface_detail),
    ("cmdk", "Command menu", _surface_cmdk),
    ("quick", "Card menu (Shift+F10)", _surface_quick),
    ("toast", "Undo toast after a quick edit", _surface_toast),
    ("ask", "Ask the PM box", _surface_ask),
    ("create", "New task dialog", _surface_create),
    ("display", "Display options popover", _surface_display),
    ("grouped", "Board grouped by priority (swimlanes)", _surface_grouped),
    ("list", "List layout (Ctrl+B)", _surface_list),
    ("views", "Views menu", _surface_views),
    ("inbox", "Inbox page", _surface_inbox),
    ("bulk", "Bulk bar with the Priority menu", _surface_bulk),
]


def sweep(out, widths=WIDTHS, themes=THEMES, only=None, log=print,
          seed_fn=None, surfaces=None):
    """``seed_fn``/``surfaces``: Sprint 11 runs it with ``seed_s11`` and
    ``SURFACES + SURFACES_S11`` (``--s11``); the defaults are Sprint 9's."""
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    results = []
    with Board(shots=out, seed_fn=seed_fn) as b:
        for w in widths:
            for th in themes:
                for name, title, fn in (surfaces or SURFACES):
                    if only and name not in only:
                        continue
                    b.viewport(w, th)
                    rec = {"surface": name, "title": title, "width": w,
                           "theme": th, "issues": [], "shot": None}
                    try:
                        b.open("/", clear=True)
                        overlay = fn(b)
                        rec["issues"] = b.layout(overlay=overlay)
                        rec["shot"] = str(b.shot("%s-%d-%s" % (name, w, th)))
                    except Exception as e:  # keep sweeping
                        rec["issues"].append("error: %s" % e)
                        with contextlib.suppress(Exception):
                            rec["shot"] = str(b.shot("%s-%d-%s-error" % (name, w, th)))
                    results.append(rec)
                    log("%-14s %4d %-5s %s" % (name, w, th,
                                                "ok" if not rec["issues"] else
                                                " | ".join(rec["issues"])))
                    with contextlib.suppress(Exception):
                        _esc_all(b)
    (out / "results.json").write_text(json.dumps(results, indent=2))
    return results


def markdown(results, verdicts=None):
    """The surface x width x theme table. ``verdicts`` maps
    (surface, width, theme) -> (PASS|FAIL, note)."""
    verdicts = verdicts or {}
    lines = ["| Surface | Width | Theme | Result | Notes |",
             "|---|---|---|---|---|"]
    for r in results:
        key = (r["surface"], r["width"], r["theme"])
        res, note = verdicts.get(key, ("FAIL" if r["issues"] else "PASS",
                                       "; ".join(r["issues"])))
        lines.append("| %s | %d | %s | %s | %s |" % (
            r["title"], r["width"], r["theme"], res,
            note.replace("|", "/") or "-"))
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sweep")
    s.add_argument("--out", required=True)
    s.add_argument("--widths", default=",".join(map(str, WIDTHS)))
    s.add_argument("--themes", default=",".join(THEMES))
    s.add_argument("--only", default="")
    s.add_argument("--md")
    s.add_argument("--s11", action="store_true",
                   help="Sprint 11: seed_s11 (long names) and the Sprint 11 surfaces too")
    v = sub.add_parser("serve")
    v.add_argument("--seconds", type=int, default=600)
    args = ap.parse_args(argv)
    if chrome_path() is None:
        print(bs.chrome_missing_message(), file=sys.stderr)
        return bs.EXIT_NO_CHROME
    if args.cmd == "sweep":
        res = sweep(args.out, [int(x) for x in args.widths.split(",")],
                    args.themes.split(","),
                    [x for x in args.only.split(",") if x] or None,
                    seed_fn=seed_s11 if args.s11 else None,
                    surfaces=SURFACES + SURFACES_S11 if args.s11 else None)
        if args.md:
            pathlib.Path(args.md).write_text(markdown(res))
        bad = sum(1 for r in res if r["issues"])
        print("%d surfaces x widths x themes, %d with issues" % (len(res), bad))
        return 0
    with Board() as b:
        print("serving %s (temp DB %s)" % (b.url, b.db_path), flush=True)
        time.sleep(args.seconds)
    return 0


if __name__ == "__main__":
    sys.exit(main())
