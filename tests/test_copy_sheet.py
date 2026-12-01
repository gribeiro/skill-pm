"""The pass-2 copy sheet, checked on the live pages (s20-small-design;
docs/design/pass-2.md section 3.7).

The sheet is a Markdown table: Where | Now | Pass 2. RULES below has one
entry per row, keyed by the row's Where cell, so a row added to the sheet
fails TestSheet until it gets its rule here. A rule is the text that must
not show any more (a regex over the page's text, or over the text of one
selector), the text that must show instead, or KEEP (the sheet keeps the
copy as it is).

Static checks always run; the Chrome check needs PM_BROWSER_TESTS=1 (and
Chrome); PM_SHOTS_DIR=<dir> keeps its screenshots."""
import re
import time
import unittest

from tests.test_board_leftovers_3 import BROWSER, ROOT
from tests.test_board_leftovers_4 import Browser
from tests.test_design_page_heads_meta import prepare

KEEP = "keep"


def sheet_rows():
    """The copy sheet's rows as (where, now, pass2), as the doc spells them."""
    text = (ROOT / "docs" / "design" / "pass-2.md").read_text(encoding="utf-8")
    part = text.split("### 3.7 Copy sheet", 1)[1].split("\n### ", 1)[0]
    rows = []
    for ln in part.splitlines():
        if not ln.startswith("| ") or ln.startswith("| Where") or ln.startswith("|---"):
            continue
        cells = [c.strip() for c in ln.strip().strip("|").split(" | ")]
        rows.append(tuple(cells[:3]))
    return rows


# Where -> {"gone": [(page, selector or None, regex)], "shown": [(page, selector or None, regex)]}
# or KEEP. Pages are the keys of PAGES. A selector scopes the regex to the
# visible text of the elements it matches; None means the whole page.
RULES = {
    "Phone lane tab (`phone.js`)": {
        "gone": [("phone", ".lane-tab-name", r"^Doing$")],
        "shown": [("phone", ".lane-tab-name", r"^In progress\b")]},
    "Squads header summary (`squads-header.js`)": {
        "gone": [("squads", None, r"\d+ squads? · "), ("squads", "header.top", r"\d+ squads?\b")],
        # The squads-list-rows head sentence (docs/design/squads.md section 14).
        "shown": [("squads", "#squads-summary",
                   r"^(Nothing needs you\. \d+ squads?[:.]|.+ (is|are) waiting for you|.+ needs? a resume|.+ can't be woken)")]},
    "Squad card (`squads.js`)": {
        "gone": [("squads", None, r"Escalations · ")]},
    "Roadmap subtitle (`roadmap.js`)": {
        "gone": [("roadmap", ".rm-sub", r"^demo\b"), ("roadmap", None, r" · ")]},
    "Roadmap sprint row (`roadmap-rows.js`)": {
        "gone": [("roadmap", None, r"Open sprint "), ("roadmap", None, r"· \d+ tasks")]},
    "Roadmap label (`roadmap.js`)": {
        "gone": [("roadmap", None, r"(?m)^\s*(Vision|VISION|Future sprints|FUTURE SPRINTS)\s*$")]},
    "Run chip (`runs.js`)": {
        # Sentence case, as the other chips ("Last run failed", "Rework 1"):
        # decided in pass-2.md ("Run chip casing"), shortened to one line at
        # 1024 px ("Run chip wording").
        "gone": [(p, None, r"run \d+ · |<1m") for p in ("board", "squad")],
        "shown": [("board", ".run-chip.running", r"^Run \d+, (just started|\d+[mhd]\b)")]},
    "Request meta (`requests.js`, `ask-view.js`)": {
        "gone": [("requests", None, r"#\d+ · ")],
        "shown": [("requests", ".req-meta", r"^#\d+, \S")]},
    "Inbox section (`inbox-view.js`)": {
        "gone": [("inbox", None, r"(?i)Waiting on you \(\d+\)")]},
    "Inbox row": {
        "gone": [("inbox", ".inbox-row", r"(?m)^\s*New\s*$")]},
    "Insights subtitle (`insights.js`)": {
        "gone": [("insights", ".ins-sub", r"^demo\b"), ("insights", None, r" · ")]},
    "KB entry meta (`kb-entry.js`)": {
        "gone": [("kb-entry", None, r" · updated| · ")],
        "shown": [("kb-entry", ".kb-facts", r"Added by .*, updated ")]},
    "Command menu footer (`cmdk.js`)": {
        "gone": [("cmdk", None, r"choose · |↑ ↓ choose")],
        "shown": [("cmdk", ".cmdk-foot", r"↑ ↓ to choose, Enter to run, Esc to close")]},
    "Board empty state (new)": {
        "shown": [("empty", None, r"No tasks yet\.? ?Ask the PM for the first ones, or write one yourself\.")]},
    "Sprint strip": {
        "gone": [(p, None, r"(?i)sprint stats|project stats") for p in ("board", "squad", "phone")]},
    "Error notice (`api.js` callers)": KEEP,
}


class TestSheet(unittest.TestCase):
    def test_every_row_has_a_rule(self):
        rows = sheet_rows()
        self.assertGreaterEqual(len(rows), 16)
        self.assertEqual(sorted(r[0] for r in rows), sorted(RULES))
        for where, now, after in rows:
            with self.subTest(where=where):
                if RULES[where] == KEEP:
                    self.assertTrue(after.startswith("keep"), after)
                else:
                    self.assertTrue(RULES[where].get("gone") or RULES[where].get("shown"))


# What a sighted reader sees ("gone": the text nodes shown on screen, one
# per line, without visually hidden ones such as .sr-only headings, which
# name a section for screen readers), or what a line reads as ("shown": the
# textContent, spaces collapsed), of the page or of each shown element
# `sel` matches.
TEXT = """((sel, kind) => {
  const shown = n => !!n && n.getClientRects().length > 0;
  const hidden = new Map();
  const tiny = e => {
    if (!e || e === document.body) return false;
    if (hidden.has(e)) return hidden.get(e);
    const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    const v = (r.width <= 1 || r.height <= 1) && cs.overflow !== 'visible' || cs.visibility === 'hidden' ||
              cs.opacity === '0' || tiny(e.parentElement);
    hidden.set(e, v);
    return v;
  };
  const seen = root => {
    const out = [], w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let t = w.nextNode(); t; t = w.nextNode()) {
      const s = t.nodeValue.trim();
      if (s && shown(t.parentElement) && !tiny(t.parentElement)) out.push(s);
    }
    return out.join('\\n');
  };
  const read = n => kind === 'gone' ? seen(n) : n.textContent.replace(/\\s+/g, ' ').trim();
  if (!sel) return [read(document.body)];
  return [...document.querySelectorAll(sel)].filter(shown).map(read);
})(%s, %r)"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestSheetInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30, prepare=prepare)

    def visit(self, path, ready, w=1440, phone=False):
        b = self.b
        if phone:
            b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844, deviceScaleFactor=1, mobile=True)
        else:
            b.size(w, 900)
        b.open(path)
        b.wait(ready, 10)
        time.sleep(0.6)   # a poll and the fit after it

    def page(self, name):
        b = self.b
        if name == "board":
            self.visit("/?project=demo", "!!document.querySelector('#board .card')")
        elif name == "squad":
            self.visit("/squad/web", "!document.getElementById('crumb').hidden && !!document.querySelector('#board .card')")
        elif name == "phone":
            self.visit("/?project=demo", "!!document.querySelector('.lane-tab-name')", phone=True)
        elif name == "empty":
            self.visit("/?project=empty", "document.body.innerText.includes('No tasks yet')")
        elif name == "squads":
            self.visit("/squads", "!!document.querySelector('.squad-card')")
        elif name == "roadmap":
            self.visit("/roadmap", "document.body.innerText.includes('Phone layout polish')")
        elif name == "inbox":
            self.visit("/inbox", "!!document.querySelector('.inbox-row')")
        elif name == "insights":
            self.visit("/insights", "!!document.querySelector('.ins-sub') && document.querySelector('.ins-sub').textContent")
        elif name == "kb-entry":
            self.visit("/kb?project=demo", "!!document.querySelector('.kb-row-title')")
            b.js("document.querySelector('a.kb-row-title, .kb-row-title a, .kb-row a').click()")
            b.wait("!!document.querySelector('.kb-facts')", 10)
            time.sleep(0.4)
        elif name == "requests":
            self.visit("/?project=demo", "!!document.querySelector('#board .card')")
            b.js("document.getElementById('requests-toggle').click()")
            b.wait("!!document.querySelector('.req-meta')", 5)
            time.sleep(0.3)
        elif name == "cmdk":
            self.visit("/?project=demo", "!!document.querySelector('#board .card')")
            for t in ("keyDown", "keyUp"):
                b.cdp.call("Input.dispatchKeyEvent", type=t, key="k", code="KeyK", windowsVirtualKeyCode=75,
                           modifiers=2)
            b.wait("document.getElementById('cmdk').open")
            time.sleep(0.3)
        else:
            raise KeyError(name)

    def test_the_sheet_holds_on_the_pages(self):
        checks = {}
        for where, rule in RULES.items():
            if rule == KEEP:
                continue
            for kind in ("gone", "shown"):
                for page, sel, rx in rule.get(kind, ()):
                    checks.setdefault(page, []).append((where, kind, sel, rx))
        for page, items in sorted(checks.items()):
            self.page(page)
            for where, kind, sel, rx in items:
                with self.subTest(page=page, where=where, kind=kind, sel=sel):
                    texts = self.b.js(TEXT % ("null" if sel is None else repr(sel), kind))
                    hits = [t for t in texts if re.search(rx, t)]
                    if kind == "gone":
                        self.assertEqual([m.group(0) for t in hits for m in [re.search(rx, t)]], [], (where, rx))
                    else:
                        self.assertTrue(hits, (where, rx, texts))
            self.b.shot("copy-sheet-%s" % page)


if __name__ == "__main__":
    unittest.main()
