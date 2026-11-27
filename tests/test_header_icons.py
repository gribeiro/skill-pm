"""Header icons (static/header-icons.js) and primary-button-last order.

The icons were compared on a 16/24/32 px contact sheet in both themes and
the header measured in headless Chrome at 390, 1024, 1280 and 1440 px; these
tests pin what that depends on."""
import re
import unittest

from tests import board_files

read = board_files.served


def paths(name):
    src = read("header-icons.js")
    m = re.search(r"\b%s: \[(.*?)\](,|\n)" % name, src, re.S)
    return tuple(re.findall(r'"(M[^"]*)"', m.group(1)))


class TestIcons(unittest.TestCase):
    def test_each_button_draws_its_own_icon(self):
        got = {n: paths(n) for n in ("inbox", "triage", "requests")}
        for n, p in got.items():
            with self.subTest(icon=n):
                self.assertTrue(p)
        self.assertEqual(len(set(got.values())), 3)
        for f, n in (("inbox.js", "inbox"), ("triage.js", "triage"), ("requests.js", "requests")):
            with self.subTest(module=f):
                src = read(f)
                self.assertIn('import { headerIcon } from "/header-icons.js";', src)
                self.assertIn('headerIcon("%s")' % n, src)
                self.assertNotIn("createElementNS", src)

    def test_icons_are_decorative_and_buttons_named(self):
        src = read("header-icons.js")
        self.assertIn('["aria-hidden", "true"]', src)
        self.assertIn('btn.title = "Inbox (G then I)";', read("inbox.js"))
        self.assertIn('link.title = "Triage (G then T)";', read("triage.js"))
        self.assertIn('btn.title = "Requests to the PM";', read("requests.js"))
        for f, name in (("inbox.js", '"Inbox"'), ("triage.js", '"Triage"'), ("requests.js", '"Requests"')):
            with self.subTest(module=f):
                self.assertIn('setAttribute("aria-label", %s' % name, read(f))

    def test_one_stroke_style(self):
        css = read("app.css")
        for sel in (".inbox-open svg", ".triage-open svg", ".requests-toggle svg"):
            with self.subTest(sel=sel):
                self.assertIn(sel + " { fill: none; stroke: currentColor; stroke-width: 1.5;"
                              " stroke-linecap: round; stroke-linejoin: round;", css)


class TestPrimaryLast(unittest.TestCase):
    def test_new_task_dialog(self):
        d = re.search(r'<dialog id="create".*?</dialog>', read("index.html"), re.S).group(0)
        self.assertLess(d.index('id="create-hint"'), d.index('id="create-cancel"'))
        self.assertLess(d.index('id="create-cancel"'), d.index('id="create-save"'))
        self.assertLess(d.index('id="create-keep"'), d.index('id="create-discard"'))
        self.assertEqual(d.count('type="submit"'), 1)

    def test_ask_box(self):
        self.assertIn("row.append(hint, myself, send);", read("ask.js"))
        self.assertIn("row.append(hint, go);", read("ask-view.js"))
        src = read("ask.js")
        self.assertLess(src.index('"ask-again"'), src.index('button("Retry"'))

    def test_inline_forms_and_confirms(self):
        for f, s in (("triage-forms.js", "row.append(no, ok);"),
                     ("views-menu.js", "row.append(no, ok);"),
                     ("views-menu.js", "”?\"), no, yes);"),
                     ("bulk-bar.js", "confirmEl.append(confirmText, no, confirmOk);"),
                     ("comments.js", "row.append(cancel, save, msg);"),
                     ("sprint-updates.js", "\"Delete this update?\"), no, yes);")):
            with self.subTest(module=f, line=s):
                self.assertIn(s, read(f))


if __name__ == "__main__":
    unittest.main()
