"""Design pass 2, the consistency pass (design-page-heads-meta; docs/design/
pass-2.md A4 and A7):

1. One page head for every page that is not the board (Inbox, Triage,
   Insights, Knowledge, Settings, Roadmap, Squads) and for a squad's board:
   css/820-page-head.css, --space-6 above the title, the title, one plain
   sentence, the page's actions on the right. No page restates the rule.
2. No " · " in page text on any surface (document titles keep it: the
   browser tab's convention). Facts side by side are a .meta-line, or a
   .meta-gap in text flow (meta-line.js), and are read aloud apart: a
   hidden or zero-size ", " sits between two facts.
3. /squads's summary is its page head's sentence, not a header item.

Static checks always run; the Chrome checks need PM_BROWSER_TESTS=1 (and
Chrome); PM_SHOTS_DIR=<dir> keeps their screenshots."""
import importlib.util
import re
import time
import unittest

from tests import board_files
from tests.test_board_leftovers_3 import BROWSER, ROOT
from tests.test_board_leftovers_4 import Browser

read = board_files.read

PAGES = {   # the page's JS and the head's class there
    "inbox-view.js": "inbox-head page-head", "triage.js": "triage-head page-head",
    "insights.js": "ins-head page-head", "settings.js": "settings-head page-head",
    "roadmap.js": "rm-head page-head", "plugin-pages.js": "page-head",
}
# Every rule that used to give one page its own title look.
OLD_HEADS = (("css/310-inbox.css", ".inbox-head h2 {"), ("css/320-triage.css", ".triage-head h2 {"),
             ("css/540-insights.css", ".ins-head h2 {"), ("css/210-settings.css", ".settings-head h2 {"),
             ("css/800-roadmap.css", ".rm-head h2 {"), ("css/600-plugin-pages.css", ".plugin-page-title {"))


class TestStatic(unittest.TestCase):
    def test_one_page_head_rule(self):
        css = read("css/820-page-head.css")
        self.assertIn("main .wrap > .page { padding-top: calc(var(--space-6) - var(--space-4)); }", css)
        self.assertIn(".page-head h2 { margin: 0; font-size: var(--text-2xl);", css)
        self.assertIn("/css/820-page-head.css", board_files.board_assets.stylesheets())
        for name, cls in PAGES.items():
            with self.subTest(page=name):
                self.assertIn('"%s"' % cls, read(name))
        for name, rule in OLD_HEADS:
            with self.subTest(css=name):
                self.assertNotIn(rule, read(name))
        html = read("index.html")
        self.assertIn('<section id="squads-view" class="page" aria-labelledby="squads-title" hidden>', html)
        self.assertNotIn('id="summary"', html)

    def test_kb_entry_keeps_the_sentence(self):
        # The entry view puts its own sentence in the head (s20-small-design).
        js = (ROOT / "pmtool" / "plugins" / "builtin" / "kb" / "static" / "kb-entry.js").read_text(encoding="utf-8")
        self.assertIn('headSub(box, "One entry of what agents working on " + ctx.project', js)

    def test_no_dotted_joins_in_page_code(self):
        # A " · " is a document title's (the tab's convention) or a comment.
        static = ROOT / "pmtool" / "static"
        files = sorted(static.glob("*.js")) + sorted((ROOT / "pmtool" / "plugins").glob("builtin/*/static/*.js"))
        bad = []
        for f in files:
            for n, ln in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                code = ln.split("//")[0] if not ln.lstrip().startswith("//") else ""
                if (" · " in code or "\\u00b7" in code or '"·"' in code) and "document.title" not in code \
                        and "title = " not in code:
                    bad.append("%s:%d %s" % (f.name, n, ln.strip()))
        self.assertEqual(bad, [])

    def test_facts_are_read_apart(self):
        js = read("meta-line.js")
        self.assertIn('export function metaSep() { return el("span", "sr-only meta-sep", ", "); }', js)
        self.assertIn('export function metaGap() { return el("span", "meta-gap", ", "); }', js)
        self.assertIn(".meta-gap { display: inline-block; width: var(--space-3); font-size: 0; white-space: pre; }",
                      read("css/820-page-head.css"))


def load_surface_shots():
    spec = importlib.util.spec_from_file_location("surface_shots", ROOT / "scripts" / "surface_shots.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def prepare(conn):
    """The surfaces' demo data (scripts/surface_shots.py): a roadmap mid-
    dialogue, a request waiting on the PM, Triage items, kb entries."""
    load_surface_shots().seed_more(conn)


# The rendered page's text, without the document title; and its page head.
TEXT = "document.body.innerText + '\\n' + document.body.textContent"
HEAD = """(() => {
  const vis = n => !!n && n.getClientRects().length > 0;
  const heads = [...document.querySelectorAll('.page .page-head h2, main .wrap > #crumb #crumb-name')].filter(vis);
  const h = heads[0], bar = document.querySelector('header.top').getBoundingClientRect();
  if (!h) return null;
  const cs = getComputedStyle(h), head = h.closest('.page-head, #crumb');
  const sub = head && (head.querySelector('.page-head-sub') || (head.nextElementSibling && head.nextElementSibling.id === 'goal' ? head.nextElementSibling : null));
  return { n: heads.length, text: h.textContent, size: cs.fontSize, weight: cs.fontWeight,
           above: Math.round(h.getBoundingClientRect().top - bar.bottom),
           sub: vis(sub) ? getComputedStyle(sub).fontSize : null };
})()"""


@unittest.skipUnless(BROWSER, "set PM_BROWSER_TESTS=1 to run Chrome checks")
class TestPagesInChrome(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = Browser(cls, n_tasks=30, prepare=prepare)

    def visit(self, path, ready):
        b = self.b
        b.open(path)
        b.wait(ready, 10)
        time.sleep(0.6)   # a poll and the fit after it

    def entry_path(self):
        """A knowledge entry's address (/kb#entry=<slug>), from the list."""
        self.b.size(1440, 900)
        self.visit("/kb?project=demo", "!!document.querySelector('a.kb-row-title')")
        href = self.b.js("document.querySelector('a.kb-row-title').getAttribute('href')")
        self.assertIn("#entry=", href)
        return href

    def test_no_dots_and_one_head(self):
        entry = self.entry_path()
        pages = (("/inbox", "!!document.querySelector('.inbox-row')", "Inbox"),
                 ("/triage", "!!document.querySelector('.triage-pick')", "Triage"),
                 ("/insights", "!!document.querySelector('.ins-sub') && document.querySelector('.ins-sub').textContent",
                  "Insights"),
                 ("/kb?project=demo", "!!document.querySelector('.kb-row-title')", "Knowledge base"),
                 # The entry view keeps the page's head and its sentence (s20-small-design).
                 (entry, "!!document.querySelector('.kb-entry-title')", "Knowledge base"),
                 ("/settings/board", "!!document.querySelector('.settings-section:not([hidden])')", "Settings"),
                 ("/settings/models", "!!document.querySelector('.settings-section:not([hidden])')", "Settings"),
                 ("/roadmap", "document.body.innerText.includes('Phone layout polish')", "Roadmap"),
                 ("/squads", "!!document.querySelector('.squad-card')", "Squads"),
                 ("/squad/web", "!document.getElementById('crumb').hidden", "web"))
        for w in (1440, 390):
            sizes = set()
            for path, ready, title in pages:
                with self.subTest(width=w, page=path):
                    if w == 390:
                        self.b.cdp.call("Emulation.setDeviceMetricsOverride", width=390, height=844,
                                        deviceScaleFactor=1, mobile=True)
                    else:
                        self.b.size(w, 900)
                    self.visit(path, ready)
                    text = self.b.js(TEXT)
                    self.assertNotIn(" · ", text, path)
                    h = self.b.js(HEAD)
                    self.assertIsNotNone(h, path)
                    self.assertEqual((h["n"], h["text"]), (1, title))
                    self.assertEqual(h["above"], 24, h)   # --space-6 under the header
                    self.assertEqual(h["weight"], "600")
                    sizes.add((h["size"], h["sub"]))
                    self.b.shot("page-head-%s-%d" % (re.sub(r"\W+", "-", path.strip("/")) or "board", w))
            self.assertEqual(sizes, {("20px", "13px")}, w)

    def test_board_and_its_panels_have_no_dots(self):
        b = self.b
        b.size(1440, 900)
        self.visit("/", "!!document.querySelector('#board .card')")
        self.assertNotIn(" · ", b.js(TEXT))
        # The Requests panel (request rows' meta lines and wait lines).
        b.js("document.getElementById('requests-toggle').click()")
        time.sleep(0.6)
        self.assertNotIn(" · ", b.js(TEXT))
        rows = b.js("[...document.querySelectorAll('.req-meta')].map(m => m.textContent)")
        self.assertTrue(rows, "no request rows")
        for r in rows:
            self.assertRegex(r, r"^#\d+, ")   # facts read apart
        b.key("Escape")
        # The command menu lists tasks with their slug and lane.
        b.cdp.call("Input.dispatchKeyEvent", type="keyDown", key="k", code="KeyK", windowsVirtualKeyCode=75,
                   modifiers=2)
        b.cdp.call("Input.dispatchKeyEvent", type="keyUp", key="k", code="KeyK", windowsVirtualKeyCode=75,
                   modifiers=2)
        b.wait("document.getElementById('cmdk').open")
        time.sleep(0.3)
        self.assertNotIn(" · ", b.js("document.getElementById('cmdk').innerText"))
        b.key("Escape")

    def test_squads_summary_reads_as_one_sentence(self):
        b = self.b
        b.size(1440, 900)
        self.visit("/squads", "!!document.querySelector('.squad-card')")
        got = b.js("""(() => ({ sub: document.getElementById('squads-summary').textContent,
          inHeader: !!document.querySelector('header.top .summary'),
          labelled: document.getElementById('squads-view').getAttribute('aria-labelledby') }))()""")
        # One sentence: who needs you, else "Nothing needs you. N squads: ..."
        # (squads-list-rows, docs/design/squads.md section 14).
        self.assertRegex(got["sub"], r"^(Nothing needs you\. \d+ squads?[:.]|.+ (is|are) waiting for you|"
                                     r".+ needs? a resume|.+ can't be woken)")
        self.assertNotIn(" · ", got["sub"])
        self.assertFalse(got["inHeader"])
        self.assertEqual(got["labelled"], "squads-title")


if __name__ == "__main__":
    unittest.main()
