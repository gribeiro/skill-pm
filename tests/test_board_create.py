"""The board's New task dialog (create.js): markup, wiring and slugify().

The browser behaviour (C, Ctrl/Cmd+Enter, Esc with a Discard prompt, focus
on the new card, phone button) was checked in headless Chrome with real key
events; these tests pin the pieces it depends on."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from pmtool import db, server
from tests import board_files

STATIC = server.STATIC_DIR
NODE = shutil.which("node")


def read(name):
    # index.html as served; "app.css" is every stylesheet (tests/board_files.py).
    return board_files.served(name)


class TestMarkup(unittest.TestCase):
    def setUp(self):
        self.html = read("index.html")
        m = re.search(r'<dialog id="create".*?</dialog>', self.html, re.S)
        self.assertIsNotNone(m)
        self.dialog = m.group(0)

    def test_dialog_is_labelled_and_fields_have_labels(self):
        self.assertIn('aria-labelledby="create-h"', self.dialog)
        self.assertIn('<h2 id="create-h">New task</h2>', self.dialog)
        for f in ("project", "title", "slug", "detail", "priority", "owner",
                  "sprint"):
            with self.subTest(field=f):
                self.assertIn('<label for="create-%s">' % f, self.dialog)
                # Each field's inline error is tied to it.
                m = re.search(r'id="create-%s"[^>]*aria-describedby="([^"]+)"'
                              % f, self.dialog)
                self.assertIsNotNone(m, f)
                self.assertIn("create-%s-err" % f, m.group(1).split())
                self.assertIn('<p class="field-error" id="create-%s-err" '
                              'hidden></p>' % f, self.dialog)
        self.assertIn('id="create-title" required aria-required="true"',
                      self.dialog)

    def test_detail_nudges_for_a_done_definition(self):
        m = re.search(r'<textarea id="create-detail"[^>]*placeholder="([^"]+)"',
                      self.dialog)
        self.assertIsNotNone(m)
        self.assertIn("Done when", m.group(1))
        self.assertIn("create-detail-help", self.dialog)
        self.assertIn("done definition someone can check", self.dialog)

    def test_actions_confirm_and_labels_slot(self):
        self.assertIn('type="submit" class="primary" id="create-save"',
                      self.dialog)
        self.assertIn('aria-keyshortcuts="Control+Enter Meta+Enter"',
                      self.dialog)
        self.assertIn('id="create-cancel"', self.dialog)
        self.assertIn('id="create-discard"', self.dialog)
        self.assertIn('id="create-keep" aria-describedby="create-confirm-text"',
                      self.dialog)
        self.assertIn('<p class="error" id="create-error" role="alert" hidden>',
                      self.dialog)
        # The labels field (task-labels) has a place to go.
        self.assertIn("task-labels: a Labels field goes here", self.dialog)
        self.assertIn("task-labels: add `b.labels`", read("create.js"))

    def test_phone_button_and_shortcut_listed(self):
        self.assertIn('id="new-task-fab" aria-keyshortcuts="c" hidden',
                      self.html)
        self.assertIn("<dt><kbd>C</kbd></dt><dd>New task (in Backlog)</dd>",
                      self.html)
        css = read("app.css")
        self.assertIn(".new-task-fab { display: none; }", css)
        self.assertRegex(css, r"@media \(max-width: 640px\) \{\n  \.create "
                              r"\.controls")
        self.assertIn(".lane-add {", css)


class TestWiring(unittest.TestCase):
    def test_app_binds_create(self):
        app = read("app.js")
        self.assertNotIn("create.js", app)
        self.assertIn('\nfeature({ name: "create", order: 150, bind: bindCreate });\n',
                      read("create.js"))

    def test_posts_to_the_api_and_uses_server_fields(self):
        js = read("create.js")
        self.assertIn('api("POST", "/api/tasks", b)', js)
        self.assertIn("err.field", js)
        self.assertIn("err.field = (data && data.field) || null;",
                      read("api.js"))
        self.assertIn('"New task"', js)
        self.assertIn('announce("Created " + name + " in Backlog")', js)

    def test_c_is_guarded(self):
        js = read("create.js")
        m = re.search(r'// `C` opens it.*?\n  \}\);', js, re.S)
        self.assertIsNotNone(m)
        body = m.group(0)
        for guard in ("typing(e.target)", "typing(document.activeElement)",
                      "dialog[open]", '[role="menu"]:not([hidden])',
                      "e.ctrlKey", "e.metaKey", "e.altKey", "e.isComposing",
                      "e.defaultPrevented"):
            self.assertIn(guard, body)

    def test_esc_is_handled_before_the_dialog_closes(self):
        js = read("create.js")
        self.assertIn('dialog.addEventListener("cancel"', js)
        self.assertRegex(js, r'e\.key === "Escape"\) \{\n\s+// Handled here')
        self.assertIn("if (dirty()) { showConfirm(); return; }", js)

    def test_feed_names_board_adds(self):
        self.assertIn('d.source === "local-board" ? "You added " : "Added "',
                      read("feed.js"))


@unittest.skipUnless(NODE, "node is not installed")
class TestSlugify(unittest.TestCase):
    SAMPLES = ["Fix the login page", "  Add a Labels field!  ", "a--b",
               "Ünïcödé títle", "x" * 60, "123 go", "!!!", "",
               "under_score and.dot", "A" * 47 + " b", "-lead-and-trail-",
               "CamelCaseTitle", "tab\tand\nnewline", "x" * 47 + "-y"]

    def test_matches_db_slugify(self):
        m = re.search(r"export function slugify\(text\) \{.*?\n\}",
                      read("create.js"), re.S)
        self.assertIsNotNone(m)
        src = m.group(0).replace("export ", "") + (
            "\nprocess.stdout.write(JSON.stringify(%s.map(slugify)));"
            % json.dumps(self.SAMPLES))
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "slug.js")
            with open(path, "w", encoding="utf-8") as f:
                f.write(src)
            out = subprocess.run([NODE, path], capture_output=True,
                                 text=True, timeout=30, check=True).stdout
        self.assertEqual(json.loads(out),
                         [db.slugify(s) for s in self.SAMPLES])


if __name__ == "__main__":
    unittest.main()
