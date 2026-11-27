"""Card controls are 44 px targets on phones and touch screens
(qa-bug-phone-move-button-40px).

Move was 40 px tall there (the phone control height, not the 44 px touch
minimum); the long-press drag grip was 24 x 40; the bulk-edit check box's
label was 44 px only with a coarse pointer, not on a phone-width window.
All three are 44 px now under "(pointer: coarse), (max-width: 640px)"
(docs/design/direction.md section 5, rule 4); Move leaves the grip 40 px
at the card's corner. Checked in headless Chrome at 390 px (touch) and
1024 px with touch, light and dark: Move 56 x 44, grip 44 x 44, check box
label 44 x 44; with a mouse at 1440 px they stay 26 / 24 px."""
import re
import unittest

from tests import board_files


def block(css, query):
    return [m.group(1) for m in
            re.finditer(re.escape("@media %s {" % query) + r"(.*?)\n\}", css, re.S)]


def decl(body, sel, prop):
    m = re.search(re.escape(sel) + r" \{([^}]*)\}", body)
    assert m, sel
    d = re.search(r"(?:^|;)\s*" + re.escape(prop) + r":\s*([^;]+)", m.group(1))
    return d.group(1).strip() if d else None


class TestCardTouchTargets(unittest.TestCase):
    def test_move_is_44px(self):
        body = block(board_files.read("css/050-keys.css"), "(max-width: 640px), (pointer: coarse)")[0]
        self.assertEqual(decl(body, ".card .move", "min-height"), "44px")
        self.assertEqual(decl(body, ".card .move", "min-width"), "56px")

    def test_grip_is_44px_and_move_leaves_it_room(self):
        body = block(board_files.read("css/040-board.css"), "(pointer: coarse), (max-width: 640px)")[0]
        pad = decl(body, ".lane .card .meta > .drag-handle", "padding").split()
        css = board_files.read("css/050-keys.css")
        base = re.search(r"\.card \.drag-handle \{([^}]*)\}", css).group(1)
        w = int(re.search(r"width: (\d+)px", base).group(1))
        h = int(re.search(r"height: (\d+)px", base).group(1))
        self.assertEqual(h + 2 * int(pad[0].rstrip("px")), 44)
        self.assertEqual(w + 2 * int(pad[1].rstrip("px")), 44)
        self.assertEqual(decl(body, ".lane .card .meta > .move", "margin-right"), "40px")

    def test_bulk_check_is_44px_on_phones_too(self):
        body = block(board_files.read("css/360-board-bulk-edit.css"), "(pointer: coarse), (max-width: 640px)")
        self.assertTrue(body)
        self.assertEqual(decl(body[0], ".bulk-pick", "min-height"), "44px")
        self.assertEqual(decl(body[0], ".bulk-pick", "min-width"), "44px")


if __name__ == "__main__":
    unittest.main()
