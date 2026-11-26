"""The ServicePM logo: the favicon (icon mark), the lockups (mark + drawn
wordmark) for the README and other uses, and the mark in the board header."""
import html.parser
import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from tests import board_files
from tests.test_server import ServerTestCase

ROOT = Path(__file__).resolve().parent.parent
SVG_NS = "{http://www.w3.org/2000/svg}"
# name: size cap in bytes
LOGO_FILES = {"favicon.svg": 1024, "logo.svg": 2048,
              "logo-light.svg": 2048, "logo-dark.svg": 2048}
EXTERNAL = re.compile(r"""(?:href\s*=\s*["']?\s*(?:https?:|//|data:)|<image\b|"""
                      r"""@import|@font-face|url\s*\(|<script\b|<foreignObject\b)""", re.I)


class TestLogoFiles(unittest.TestCase):
    def test_files_are_small_self_contained_svg(self):
        for name, cap in LOGO_FILES.items():
            with self.subTest(file=name):
                path = Path(board_files.STATIC) / name
                data = path.read_bytes()
                self.assertLessEqual(len(data), cap)
                root = ET.fromstring(data)  # valid XML
                self.assertEqual(root.tag, SVG_NS + "svg")
                self.assertRegex(root.get("viewBox") or "", r"^0 0 [\d.]+ 32$")
                self.assertIsNone(EXTERNAL.search(data.decode("utf-8")))
                self.assertEqual(root.find(SVG_NS + "title").text, "ServicePM")

    def test_favicon_is_square_and_follows_the_colour_scheme(self):
        text = board_files.read("favicon.svg")
        self.assertIn('viewBox="0 0 32 32"', text)
        # A standalone image can't read the page's tokens: it follows the
        # OS scheme through its own color-scheme and light-dark() fills.
        for t in (text, board_files.read("logo.svg")):
            self.assertIn("svg{color-scheme:light dark}", t)
            self.assertIn("light-dark(#", t)

    def test_page_links_the_favicon(self):
        self.assertIn('<link rel="icon" href="/favicon.svg" type="image/svg+xml">',
                      board_files.page())

    def test_readme_opens_with_the_logo(self):
        first = (ROOT / "README.md").read_text().splitlines()[0]
        self.assertIn('srcset="pmtool/static/logo-dark.svg"', first)
        self.assertIn('<img src="pmtool/static/logo-light.svg" alt="ServicePM"', first)


class _Header(html.parser.HTMLParser):
    """The h1 link's accessible text (aria-hidden subtrees skipped) and its svg."""

    def __init__(self):
        super().__init__()
        self.stack, self.in_link, self.text, self.svg = [], False, "", None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "a" and self.stack == ["h1"]:
            self.in_link = True
        if self.in_link and tag == "svg":
            self.svg = a
        self.stack.append(tag if not a.get("aria-hidden") == "true" else "hidden:" + tag)

    def handle_endtag(self, tag):
        while self.stack:
            if self.stack.pop().split(":")[-1] == tag:
                break
        if tag == "a":
            self.in_link = False

    def handle_startendtag(self, tag, attrs):
        if tag not in ("path", "rect", "circle"):
            self.handle_starttag(tag, attrs)
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.in_link and not any(t.startswith("hidden:") for t in self.stack):
            self.text += data


class TestHeaderMark(unittest.TestCase):
    def test_header_link_has_the_mark_and_keeps_its_name(self):
        m = re.search(r"<h1>.*?</h1>", board_files.page(), re.S)
        p = _Header()
        p.feed(m.group(0))
        self.assertEqual(p.text, "ServicePM")
        self.assertIsNotNone(p.svg)
        self.assertEqual(p.svg.get("aria-hidden"), "true")
        self.assertEqual(p.svg.get("focusable"), "false")
        self.assertEqual(p.svg.get("viewbox"), "0 0 32 32")  # html.parser lowercases names

    def test_mark_colours_are_tokens(self):
        css = board_files.css()
        rules = re.findall(r"\.brand-mark [a-z]+ \{([^}]*)\}", css)
        self.assertTrue(rules)
        for body in rules:
            self.assertNotRegex(body, r"#[0-9a-fA-F]{3,8}\b|rgb\(")
        self.assertIn("var(--accent)", css)


class TestLogoServed(ServerTestCase):
    def test_logo_files_are_served_as_svg(self):
        for name in LOGO_FILES:
            with self.subTest(file=name):
                resp, data = self.request("GET", "/" + name)
                self.assertEqual(resp.status, 200)
                self.assertTrue(resp.getheader("Content-Type").startswith("image/svg+xml"))
                self.assertEqual(data, (Path(board_files.STATIC) / name).read_bytes())


if __name__ == "__main__":
    unittest.main()
