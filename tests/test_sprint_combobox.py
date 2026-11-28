"""The searchable Sprint fields (static/combobox.js, static/sprint-picker.js).

The header Sprint filter, the detail sheet's Sprint field and the New task
form's are comboboxes: an input with role="combobox" over a listbox, kept in
step with the original <select>, which stays in the page (hidden) with its
id, options and change event so every reader of it keeps working. These
tests pin the markup, the wiring and the CSS and, when Node is installed,
run the filtering, keyboard-movement and sprint-describing logic. The
behaviour in a real browser (60 sprints, 390/1024/1440 px, both themes) was
checked in headless Chrome over the DevTools protocol."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import board_files

read = board_files.served

FIELDS = (("sprint", "sprint-filter-name"), ("detail-sprint", "detail-sprint-name"),
          ("create-sprint", "create-sprint-name"))


class TestMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")

    def test_selects_and_labels_are_as_before(self):
        # The page is unchanged: sprint-picker.js points each label at its
        # box and gives the word "Sprint" an id for aria-labelledby.
        self.assertIn('<label class="filter" for="sprint" id="sprint-wrap" hidden><span class="filter-name">Sprint</span>', self.html)
        self.assertIn('<label id="detail-sprint-wrap" hidden>Sprint <select id="detail-sprint"></select></label>', self.html)
        self.assertIn('<label for="create-sprint">Sprint</label>', self.html)
        for sel, _ in FIELDS:
            self.assertEqual(self.html.count('<select id="%s"' % sel), 1)

    def test_labels_name_the_boxes(self):
        src = read("sprint-picker.js")
        self.assertIn('var n = label.querySelector(".filter-name");', src)
        self.assertIn('t.replaceWith(n, " ");', src)
        self.assertIn('if (label) label.htmlFor = f[0] + "-combo";', src)
        self.assertIn("labelledBy: name", src)

    def test_wraps_still_start_hidden(self):
        self.assertIn('id="sprint-wrap" hidden>', self.html)
        self.assertIn('<label id="detail-sprint-wrap" hidden>', self.html)
        self.assertIn('<div class="field" id="create-sprint-wrap" hidden>', self.html)

    def test_new_ids_are_unique(self):
        ids = re.findall(r'\bid="([^"]+)"', self.html)
        self.assertEqual(len(ids), len(set(ids)), "duplicate ids in index.html")
        # Nothing in the page or another module already uses the ids the
        # boxes create.
        made = ({s + "-combo" for s, _ in FIELDS} | {s + "-combo-list" for s, _ in FIELDS}
                | {n for _, n in FIELDS})
        self.assertFalse(made & set(ids))
        for name in board_files.MODULES:
            if name in ("combobox.js", "sprint-picker.js"):
                continue
            src = read(name)
            for i in made:
                self.assertNotIn('"%s"' % i, src, "%s uses %s" % (name, i))


class TestWiring(unittest.TestCase):
    def test_features(self):
        f = board_files.features()
        self.assertEqual(f["combobox"][:2], ("combobox.js", 450))
        self.assertEqual(f["sprint-picker"][:2], ("sprint-picker.js", 451))
        self.assertIn("bind: bindSprintPicker", f["sprint-picker"][2])
        self.assertIn("render: refreshPickers", f["sprint-picker"][2])

    def test_the_three_selects_use_the_module(self):
        src = read("sprint-picker.js")
        self.assertIn('import { selectCombobox } from "/combobox.js";', src)
        for sel, name in FIELDS:
            self.assertIn('["%s", "%s",' % (sel, name), src)
        self.assertIn('emptyText: "No sprint matches"', src)
        # The readers of the selects are unchanged.
        self.assertIn('sprintSel = $("sprint")', read("board.js"))
        self.assertIn('sprintSel.addEventListener("change"', read("board.js"))
        self.assertIn('$("detail-sprint")', read("detail.js"))
        self.assertIn('sprint: $("create-sprint")', read("create.js"))
        self.assertIn('document.getElementById("sprint")', read("stale.js"))

    def test_aria_combobox_pattern(self):
        src = read("combobox.js")
        for attr in ('setAttribute("role", "combobox")', 'setAttribute("aria-expanded", "false")',
                     'setAttribute("aria-controls", listId)', 'setAttribute("aria-autocomplete", "list")',
                     'setAttribute("aria-labelledby", o.labelledBy)', 'setAttribute("role", "listbox")',
                     'setAttribute("role", "option")', '"aria-activedescendant"', '"aria-selected"',
                     'setAttribute("role", "status")'):
            self.assertIn(attr, src)
        self.assertNotIn("innerHTML", src)

    def test_keys(self):
        src = read("combobox.js")
        for k in ('"ArrowDown"', '"ArrowUp"', '"Enter"', '"Escape"', '"Tab"'):
            self.assertIn(k, src)
        # Home/End and Page Up/Down: combo-scroll.js's PAGE_KEYS.
        self.assertIn("PAGE_KEYS[k] && open", src)
        self.assertIn('{ Home: "first", End: "last", PageUp: -8, PageDown: 8 }', read("combo-scroll.js"))
        # Esc with the list open (or text typed) stays in the box; the
        # second one reaches the dialog.
        esc = src[src.index('k === "Escape"'):src.index('k === "Tab"')]
        self.assertIn("if (!open && !dirty) return;", esc)
        self.assertIn("e.stopPropagation();", esc)
        self.assertIn("e.preventDefault();", esc)

    def test_select_shim(self):
        src = read("combobox.js")
        # A pick sets the select and fires its events, as a user's change did.
        self.assertIn('sel.dispatchEvent(new Event("change", { bubbles: true }));', src)
        self.assertIn('sel.dispatchEvent(new Event("input", { bubbles: true }));', src)
        # Code that sets .value (board.js, detail.js, create.js, the command
        # menu, stale.js) or rebuilds the options updates the box.
        self.assertIn('Object.defineProperty(sel, "value"', src)
        self.assertIn("observe(sel, { childList: true, subtree: true, characterData: true })", src)
        # create.js marks and focuses a field with an error.
        self.assertIn('"aria-invalid", "aria-describedby"', src)
        self.assertIn("sel.focus = function", src)
        # The command menu skips selects inside [hidden]: hide by class.
        self.assertNotIn("sel.hidden", src)
        self.assertIn('sel.classList.add("combo-native")', src)

    def test_popover_list(self):
        src = read("combobox.js")
        self.assertIn('pop.setAttribute("popover", "manual")', src)
        self.assertIn('input.closest("dialog[open]")', src)
        self.assertIn("window.visualViewport", src)


class TestStyles(unittest.TestCase):
    def setUp(self):
        self.css = read("app.css")
        with open(os.path.join(board_files.STATIC, "css", "450-sprint-combobox.css"), encoding="utf-8") as f:
            self.own = f.read()

    def test_native_select_hidden_by_class(self):
        self.assertIn("select.combo-native { display: none; }", self.own)

    def test_touch_rows_and_phone_text(self):
        m = re.search(r"@media \(pointer: coarse\), \(max-width: 640px\) \{\s*\.combo-opt \{ min-height: 44px;", self.own)
        self.assertIsNotNone(m)
        self.assertIn(".combo-opt {", self.own)
        self.assertIn("min-height: 32px;", self.own)
        self.assertIn(":is(.combo-input, .combo-sizer) { font-size: var(--text-lg); }", self.own)

    def test_header_caps_match_the_select(self):
        # 010-header.css caps the select it replaces at 136 px (120 px on
        # touch) between 641 and 1279 px.
        self.assertIn("header.top .bar #sprint { max-width: 136px; }", self.css)
        self.assertIn("header.top .bar #sprint-wrap .combo { max-width: 136px; }", self.own)
        self.assertIn("header.top .bar #sprint { max-width: 120px; }", self.css)
        self.assertIn("header.top .bar #sprint-wrap .combo { max-width: 120px; }", self.own)

    def test_tokens_only(self):
        self.assertNotRegex(self.own, r"#[0-9a-fA-F]{3,8}\b|rgba?\(")
        self.assertIn("/* contrast: fg on accent-soft text:", self.own)


NODE = shutil.which("node")
CORE = """
export function feature() {}
export function el(tag, cls, text) { return { tag, cls, text }; }
export var $ = () => null, ALL = "", NO_SPRINT = "none", SPRINT_PREFIX = "s:";
"""
RUN = r"""
const C = await import("./combobox.js");
const P = await import("./sprint-picker.js");
const opts = [
  { value: "", label: "All sprints", pinned: true },
  { value: "s:Now", label: "Now", search: "Now" },
  { value: "s:Pay 1", label: "Pay 1", search: "Pay 1", disabled: true },
  { value: "s:pay 2", label: "pay 2", search: "pay 2" },
  { value: "s:Later", label: "Later", search: "Later" },
  { value: "none", label: "No sprint", pinned: true }];
const vals = (r) => r.rows.map((x) => x.value);
const out = {};
out.all = C.matchRows(opts, "");
out.pay = C.matchRows(opts, "PAY");
out.none = C.matchRows(opts, "zzz");
out.space = C.matchRows(opts, "  now ");
for (const k of ["all", "pay", "none", "space"]) out[k] = { rows: vals(out[k]), matches: out[k].matches, first: out[k].first };
const rows = C.matchRows(opts, "").rows;
out.move = [C.moveActive(rows, "s:Now", 1), C.moveActive(rows, "s:pay 2", -1), C.moveActive(rows, "none", 1),
            C.moveActive(rows, "", -1), C.moveActive(rows, null, 1), C.moveActive(rows, null, -1),
            C.moveActive(rows, "s:Later", "first"), C.moveActive(rows, "", "last"), C.moveActive([], null, 1)];
const pin = ["", "none"];
out.describe = [P.describeSprint("s:Now", "Now (active)", "s:", pin), P.describeSprint("s:Next", "Next", "s:", pin),
                P.describeSprint("s:Old", "Old (closed)", "s:", pin), P.describeSprint("", "All sprints", "s:", pin),
                P.describeSprint("none", "No sprint", "s:", pin), P.describeSprint("Now", "Now (active)", "", [""]),
                P.describeSprint("", "No sprint", "", [""]), P.describeSprint("A (b)", "A (b)", "", [""])];
out.count = [P.countText(1), P.countText(3)];
console.log(JSON.stringify(out));
"""


def run_node():
    tmp = tempfile.mkdtemp()
    try:
        fix = lambda s: (s.replace('from "/core.js"', 'from "./core.js"').replace('from "/combobox.js"', 'from "./combobox.js"')
                         .replace('from "/combo-scroll.js"', 'from "./combo-scroll.js"')
                         .replace('from "/combo-reselect.js"', 'from "./combo-reselect.js"'))
        files = {"combobox.js": fix(read("combobox.js")), "sprint-picker.js": fix(read("sprint-picker.js")),
                 "combo-scroll.js": fix(read("combo-scroll.js")),
                 "combo-reselect.js": fix(read("combo-reselect.js")),
                 "core.js": CORE, "run.mjs": RUN, "package.json": '{"type": "module"}'}
        for name, text in files.items():
            with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                f.write(text)
        res = subprocess.run([NODE, os.path.join(tmp, "run.mjs")], capture_output=True, text=True, timeout=30)
        if res.returncode:
            raise AssertionError(res.stderr)
        return json.loads(res.stdout)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(NODE, "node is not installed")
class TestBehaviour(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_node()

    def test_filtering(self):
        o = self.out
        self.assertEqual(o["all"]["rows"], ["", "s:Now", "s:Pay 1", "s:pay 2", "s:Later", "none"])
        self.assertEqual(o["all"]["matches"], 4)
        # Case-insensitive substring; pinned rows stay; the first enabled
        # match is highlighted (Pay 1 is disabled).
        self.assertEqual(o["pay"], {"rows": ["", "s:Pay 1", "s:pay 2", "none"], "matches": 2, "first": "s:pay 2"})
        self.assertEqual(o["none"], {"rows": ["", "none"], "matches": 0, "first": None})
        self.assertEqual(o["space"]["rows"], ["", "s:Now", "none"])

    def test_moving(self):
        self.assertEqual(self.out["move"], ["s:pay 2", "s:Now", "none", "", "", "none", "", "none", None])

    def test_describe(self):
        d = self.out["describe"]
        self.assertEqual(d[0], {"label": "Now", "search": "Now", "status": "Active", "group": "Active"})
        self.assertEqual(d[1]["status"], "Planned")
        self.assertEqual(d[2]["group"], "Closed")
        self.assertEqual(d[3], {"pinned": True, "search": "All sprints"})
        self.assertTrue(d[4]["pinned"])
        self.assertEqual(d[5]["label"], "Now")
        self.assertTrue(d[6]["pinned"])
        # A name with brackets of its own is not a status.
        self.assertEqual((d[7]["label"], d[7]["status"]), ("A (b)", "Planned"))

    def test_count(self):
        self.assertEqual(self.out["count"], ["1 sprint matches", "3 sprints match"])


if __name__ == "__main__":
    unittest.main()
