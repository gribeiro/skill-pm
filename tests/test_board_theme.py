"""The board's System / Light / Dark switch (theme.js, app.css, index.html).

Browser behaviour (no flash, the six theme x OS cases, blocked storage) was
checked in headless Chrome; these pin what can be read from the files."""
import os
import re
import unittest

from pmtool import server
from tests import board_files
from tests.test_server import ServerTestCase


def static(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


class TestThemeSwitch(ServerTestCase):
    def test_theme_js_is_a_blocking_classic_script_in_head_before_the_css(self):
        _, html = self.request("GET", "/")
        head = html[:html.index(b"</head>")]
        # Not a module, not defer/async: it must run before the first paint.
        self.assertIn(b'<script src="/theme.js"></script>', head)
        self.assertLess(head.index(b'name="color-scheme"'),
                        head.index(b"/theme.js"))
        self.assertLess(head.index(b"/theme.js"), head.index(b"/app.css"))
        resp, js = self.request("GET", "/theme.js")
        self.assertEqual(resp.status, 200)
        self.assertRegex(resp.getheader("Content-Type"), r"javascript")

    def test_markup_is_a_labelled_group_of_three_pressed_buttons(self):
        _, html = self.request("GET", "/")
        m = re.search(rb'<div class="theme-switch" id="theme-switch" role="group" '
                      rb'aria-labelledby="theme-label">(.*?)</div>', html, re.S)
        self.assertIsNotNone(m)
        self.assertIn(b'id="theme-label">Mode<', m.group(1))
        # Icon buttons named by aria-label (test_board_polish.py pins the rest).
        btns = re.findall(rb'<button type="button" data-theme-choice="(\w+)" '
                          rb'aria-pressed="(\w+)" aria-label="(\w+) mode"', m.group(1))
        self.assertEqual(btns, [(b"system", b"true", b"System"),
                                (b"light", b"false", b"Light"),
                                (b"dark", b"false", b"Dark")])
        # In the header bar, after the live status (its right end).
        bar = html[html.index(b'class="wrap bar"'):html.index(b'id="filter-row"')]
        self.assertLess(bar.index(b'id="live"'), bar.index(b'class="theme-switch"'))

    def test_storage_is_guarded_and_the_attribute_is_the_only_switch(self):
        js = static("theme.js")
        self.assertEqual(js.count("localStorage."), 5)  # the mode (3), the theme (2)
        for call in re.finditer(r"localStorage\.", js):
            before = js[:call.start()]
            # Every storage access sits inside a try block.
            self.assertGreater(before.rfind("try {"), before.rfind("}"), call.group(0))
        self.assertIn('root.setAttribute("data-theme", v)', js)
        self.assertIn('root.removeAttribute("data-theme")', js)
        self.assertIn('var CHOICES = ["system", "light", "dark"];', js)
        self.assertIn('document.addEventListener("DOMContentLoaded", wire)', js)
        self.assertNotIn("innerHTML", js)

    def test_css_follows_data_theme_and_the_os(self):
        css = re.sub(r"/\*.*?\*/", "", static("app.css"), flags=re.S)
        root = re.search(r":root\s*\{([^}]*)\}", css).group(1)
        self.assertIn("color-scheme: light dark;", root)
        self.assertIn("--bg: light-dark(#f3f4f1, #151a17);", root)
        self.assertIn(':root[data-theme="light"] { color-scheme: light; }', css)
        self.assertIn(':root[data-theme="dark"] { color-scheme: dark; }', css)
        # Nothing reads the OS scheme directly any more: app.css, the page
        # and its scripts all go through color-scheme on <html>.
        for dirpath, _, names in os.walk(server.STATIC_DIR):
            for name in names:
                if name.endswith(".woff2"):
                    continue    # a theme's bundled font: binary, not text
                name = os.path.relpath(os.path.join(dirpath, name), server.STATIC_DIR)
                with self.subTest(file=name):
                    text = static(name)
                    self.assertNotIn("prefers-color-scheme", text)
                    self.assertNotRegex(text, r"matchMedia\([^)]*color-scheme")
        if False:
            with self.subTest():
                text = ""
                self.assertNotIn("prefers-color-scheme", text)
                self.assertNotRegex(text, r"matchMedia\([^)]*color-scheme")
        # Nothing else sets color-scheme, which would break light-dark().
        self.assertEqual(len(re.findall(r"color-scheme\s*:", css)), 3)

    def test_phone_puts_the_switch_in_the_filters_disclosure(self):
        css = static("app.css")
        self.assertIn("header.top:not(.filters-open) .theme-switch { display: none; }", css)
        self.assertIn(".filters-open .theme-switch { order: 10;", css)
        blocks = re.findall(r"@media \(max-width: 640px\), \(pointer: coarse\) \{(.*?)\n\}", css, re.S)
        self.assertTrue(any(".theme-opts button { min-width: 44px; min-height: 44px;" in b
                            for b in blocks))
        # The 44 px override comes after the 24 px base rule.
        self.assertGreater(css.index(".theme-opts button { min-width: 44px;"),
                           css.index(".theme-opts button { min-width: 24px;"))
        self.assertIn(".theme-opts button { min-width: 24px; min-height: 24px;", css)


if __name__ == "__main__":
    unittest.main()
