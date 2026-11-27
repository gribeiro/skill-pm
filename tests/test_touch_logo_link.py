"""The header's home (logo) link is a 44 px target on touch screens
(qa-bug-touch-logo-link-24px).

Every other header control is 44 px under (pointer: coarse); the link
around the 24 px mark was 24 x 24. It is 44 x 44 now, the mark centred.
Where the mark is alone (641-1439 px) negative margins give the extra
20 px back (14 px into the bar's 16 px inset, 6 px into the gap after it),
so the one-row header keeps its width: at 1024 px with three-digit counts
there is no 20 px to spare. Checked in headless Chrome at 1024, 1280 and
1440 px with touch, light and dark, on /, /squads and /inbox: 44 x 44, one
row, no overlap with the views."""
import re
import unittest

from tests import board_files


def block(css, query):
    m = re.search(re.escape("@media %s {" % query) + r"(.*?)\n\}", css, re.S)
    return m.group(1) if m else None


class TestTouchLogoLink(unittest.TestCase):
    def setUp(self):
        self.css = board_files.read("css/290-servicepm-logo.css")

    def test_44px_on_touch(self):
        body = block(self.css, "(pointer: coarse)")
        self.assertIsNotNone(body)
        rule = re.search(r"header\.top h1 a \{([^}]*)\}", body).group(1)
        for want in ("min-width: 44px", "min-height: 44px", "justify-content: center"):
            self.assertIn(want, rule)

    def test_takes_no_extra_room_where_the_mark_is_alone(self):
        body = block(self.css, "(pointer: coarse) and (min-width: 641px) and (max-width: 1439px)")
        self.assertIsNotNone(body)
        self.assertIn("header.top h1 a { margin-inline: -14px -6px; }", body)
        # -14 fits the bar's inset; -6 is the touch gap below 1280 px, so
        # the link's box ends where the views begin and overlaps nothing.
        header = board_files.read("css/010-header.css")
        touch = block(header, "(pointer: coarse) and (min-width: 641px) and (max-width: 1279px)")
        self.assertIn(".bar { column-gap: var(--space-1-5); }", touch)
        # 44 - 14 - 6 = 24: the mark's own width, as with a mouse.
        self.assertIn('width="24" height="24"', board_files.page())


if __name__ == "__main__":
    unittest.main()
