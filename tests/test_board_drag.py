"""Dragging cards by their grip (static/drag.js), and the board fixes that
came with it: the open sheet's task being deleted, the Activity rail's
height, the phone header row. Behaviour (text selection, CDP drags, sheet
notice, page widths, lane header positions) is checked in headless Chrome;
these tests pin the pieces it relies on."""
import re
import unittest

from tests.test_board_lanes import decl, read, rule


class TestDragHandle(unittest.TestCase):
    def setUp(self):
        self.js = read("drag.js")
        self.board = read("board.js")
        self.css = read("app.css")

    def test_only_the_grip_is_draggable(self):
        self.assertNotIn("draggable", self.board)
        self.assertIn('var h = el("span", "drag-handle");', self.js)
        self.assertIn("h.draggable = true;", self.js)
        # Out of the Tab order and the accessibility tree: Move and
        # Shift+arrows (keys.js) are the keyboard and screen reader path.
        self.assertIn('h.setAttribute("aria-hidden", "true");', self.js)
        self.assertNotIn("tabIndex", self.js)

    def test_the_card_is_the_drag_image(self):
        self.assertIn("e.dataTransfer.setDragImage(c, e.clientX - r.left, e.clientY - r.top);", self.js)
        # A drag of selected text inside the card stays the browser's own.
        self.assertIn("if (e.target !== h && e.target !== c) return;", self.js)

    def test_lanes_are_drop_targets(self):
        self.assertIn("bindLaneDrop(lane);", self.board)
        self.assertIn("to = lane.dataset.status;", self.js)
        self.assertIn("edit(id, { status: to })", self.js)

    def test_a_selection_does_not_open_the_sheet(self):
        self.assertIn("export function selecting(c, e)", self.js)
        self.assertIn("s.isCollapsed", self.js)
        # Only a click that moved (a drag across the text) counts; keyboard
        # clicks (detail 0) always open the sheet.
        self.assertIn("if (!e.detail) return false;", self.js)
        self.assertIn("Math.abs(e.clientX - down.x) > 3", self.js)
        self.assertIn('"a, button, input, select, textarea, .drag-handle"', self.board)

    def test_title_text_selects_and_grip_shows_on_hover_focus_touch(self):
        self.assertEqual(decl(rule(self.css, ".card-title"), "user-select"), "text")
        self.assertEqual(decl(rule(self.css, ".card .drag-handle"), "opacity"), "0")
        self.assertRegex(self.css, r"\.card:hover \.drag-handle, \.card:focus-within \.drag-handle[^{]*\{ opacity: 1; \}")
        m = re.search(r"@media \(hover: none\), \(pointer: coarse\) \{\n  \.card \.drag-handle \{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertEqual(decl(m.group(1), "opacity"), "1")


class TestSheetTaskGone(unittest.TestCase):
    def test_deleted_task_closes_the_sheet_with_a_notice(self):
        js = read("detail.js")
        self.assertIn("if (!t) { if (shown && shown.id === id) taskGone(); return; }", js)
        self.assertIn('"was deleted" : "is no longer on this board"', js)
        self.assertIn("if (err.status === 404) { taskGone(true); return; }", js)
        # Deleted means a poll's task_delete event named it (no extra fetch).
        self.assertIn('if (e.kind === "task_delete" && e.task_id) deleted[e.task_id] = true;', js)
        self.assertIn("bind: bindDetail, onEvents: onEvents", read("detail.js"))
        # Focus goes to the task's lane when its card is gone.
        self.assertIn("if (!c && goneLane) c = boardEl.querySelector", js)


class TestLayoutFixes(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")

    def test_activity_rail_follows_the_measured_top_bar(self):
        m = re.search(r"  \.activity, \.activity\.open \{([^}]*)\}", self.css)
        self.assertIsNotNone(m)
        self.assertEqual(decl(m.group(1), "top"), "calc(var(--top-h, 64px) + 12px)")
        # Never taller than the lanes' column (lane max-height + 8 px).
        self.assertEqual(decl(m.group(1), "max-height"), "calc(100dvh - var(--top-h, 64px) - 56px)")
        # Less the pinned sprint band (020-sprint.css, --band-pin; 0 without it).
        self.assertEqual(decl(rule(self.css, ".lane"), "max-height"),
                         "calc(100dvh - var(--top-h, 64px) - var(--band-pin, 0px) - 64px)")
        self.assertNotIn("--feed-top", self.css + read("feed.js"))

    def test_phone_header_row_has_no_spacer_gap(self):
        self.assertIn("  .bar > .spacer { display: none; }", self.css)
        self.assertIn("  .live { flex: none; padding: 0 2px; margin-left: auto; }", self.css)
        self.assertIn("  .views a { display: inline-flex; align-items: center; min-height: 40px; padding-inline: 6px; }", self.css)


if __name__ == "__main__":
    unittest.main()
