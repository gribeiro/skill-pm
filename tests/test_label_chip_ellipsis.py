"""A long label on a card ends in an ellipsis (qa-bug-label-chip-no-ellipsis).

The card's .label-chip was an inline-flex box with overflow hidden and
text-overflow: ellipsis, but text-overflow does nothing to the text of a
flex container, so "needs-design-review-from-team" was cut mid-letter and
lost the pill's right end. The chip is an inline-block now; the full name
stays its text (screen readers) and its title (pointer). Checked in
headless Chrome at 1024 and 1440 px, light and dark (QA's
test_long_label_chip_shows_ellipsis)."""
import re
import unittest

from tests import board_files


def rules(css, selector):
    """The declaration blocks of every rule whose selector list is exactly
    ``selector``, in cascade order."""
    out = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if m.group(1).split("*/")[-1].strip() == selector:
            out.append(m.group(2))
    return out


class TestCardChip(unittest.TestCase):
    def setUp(self):
        self.css = board_files.css()

    def test_chip_is_a_block_box_that_truncates(self):
        decl = " ".join(rules(self.css, ".label-chip"))
        displays = re.findall(r"display:\s*([\w-]+)", decl)
        self.assertTrue(displays)
        self.assertEqual(displays[-1], "inline-block")  # not (inline-)flex
        for want in ("white-space: nowrap", "overflow: hidden", "text-overflow: ellipsis",
                     "max-width: 100%", "border-radius: var(--radius-pill)"):
            self.assertIn(want, decl)

    def test_no_later_card_rule_makes_it_flex_again(self):
        for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", self.css):
            sel = m.group(1).split("*/")[-1]
            if ".label-chip" in sel and ".label-list" not in sel and ":where" not in sel:
                self.assertNotRegex(m.group(2), r"display:\s*(inline-)?flex", sel.strip())

    def test_sheet_chips_keep_their_flex_row(self):
        # The detail sheet's chips hold the name and a remove button.
        decl = " ".join(rules(self.css, ".label-list .label-chip"))
        self.assertIn("display: inline-flex", decl)
        self.assertIn("align-items: center", decl)

    def test_full_name_is_the_text_and_the_title(self):
        js = board_files.read("labels.js")
        self.assertIn('var c = el(tag || "span", "label-chip", name);', js)
        self.assertIn("c.title = name;", js)


if __name__ == "__main__":
    unittest.main()
