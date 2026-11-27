"""scripts/contrast_check.py: the board's tokens keep WCAG contrast in both
themes (4.5:1 for text, 3:1 for borders and focus rings)."""

import importlib.util
import pathlib
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "contrast_check.py"

_spec = importlib.util.spec_from_file_location("contrast_check", SCRIPT)
cc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cc)


class ContrastScriptTest(unittest.TestCase):
    def test_script_passes_on_app_css(self):
        proc = subprocess.run([sys.executable, str(SCRIPT)], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn(", 0 under the threshold", proc.stdout)
        self.assertNotIn("FAIL", proc.stdout)

    def test_every_pair_is_checked_in_both_themes(self):
        rows = cc.check(cc.CSS.read_text(encoding="utf-8"))
        self.assertEqual(len(rows), 2 * len(cc.PAIRS))
        self.assertEqual({r[0] for r in rows}, {"light", "dark"})
        pairs = {(fg, bg, m) for fg, bg, m, _ in cc.PAIRS}
        for need in (("border", "card", 3.0), ("border", "lane", 3.0),
                     ("border", "bg", 3.0), ("focus", "card", 3.0),
                     ("muted", "lane", 4.5), ("warn", "bg", 4.5)):
            self.assertIn(need, pairs)

    def test_feature_stylesheets_add_pairs_and_tokens(self):
        css = (":root { --a: #000000; --b: #ffffff; }\n"
               "/* contrast: a on b text: widget text */\n"
               ":root { --c: light-dark(#767676, #ffffff); }\n"
               "/* contrast: c on b ui: widget border */")
        self.assertEqual(cc.css_pairs(css), [("a", "b", 4.5, "widget text"),
                                             ("c", "b", 3.0, "widget border")])
        self.assertEqual(cc.themes(css)["dark"]["c"], "#ffffff")
        # The script reads app.css and then every static/css/*.css file.
        self.assertTrue(cc.page_css().startswith(cc.CSS.read_text(encoding="utf-8")))

    def test_known_ratios(self):
        self.assertAlmostEqual(cc.ratio("#000000", "#ffffff"), 21.0, places=2)
        self.assertAlmostEqual(cc.ratio("#777777", "#ffffff"), 4.48, places=2)
        self.assertEqual(cc.ratio("#123456", "#123456"), 1.0)

    def test_light_dark_pairs_and_shared_tokens(self):
        t = cc.themes(":root { --a: light-dark(#ffffff, #111111); --b: #000000; }\n"
                      ':root[data-theme="dark"] { color-scheme: dark; }')
        self.assertEqual(t["light"], {"a": "#ffffff", "b": "#000000"})
        self.assertEqual(t["dark"], {"a": "#111111", "b": "#000000"})

    def test_a_second_dark_palette_is_refused(self):
        # The dark values live only in light-dark() pairs; a hand-kept
        # prefers-color-scheme copy could drift from them.
        for sel in (":root", ':root:not([data-theme="light"])'):
            css = (":root { --a: light-dark(#ffffff, #111111); }\n"
                   "@media (prefers-color-scheme: dark) { %s { --a: #222222; } }" % sel)
            with self.subTest(selector=sel), self.assertRaises(ValueError):
                cc.themes(css)

    def test_every_colour_token_has_a_dark_value(self):
        t = cc.themes(cc.CSS.read_text(encoding="utf-8"))
        self.assertEqual(set(t["light"]), set(t["dark"]))
        self.assertEqual(len(t["light"]), 22)
        self.assertEqual(t["light"]["bg"], "#f3f4f1")
        self.assertEqual(t["dark"]["bg"], "#151a17")

    def test_a_weak_border_fails(self):
        css = cc.CSS.read_text(encoding="utf-8").replace(
            "--border: light-dark(#7c857e,", "--border: light-dark(#d3d8cf,")
        self.assertNotEqual(css, cc.CSS.read_text(encoding="utf-8"))
        with tempfile.NamedTemporaryFile("w", suffix=".css", delete=False) as f:
            f.write(css)
        self.addCleanup(pathlib.Path(f.name).unlink)
        proc = subprocess.run([sys.executable, str(SCRIPT), "--css", f.name],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 1)
        self.assertRegex(proc.stdout, r"FAIL default\s+light --border\s+on --card")


if __name__ == "__main__":
    unittest.main()
