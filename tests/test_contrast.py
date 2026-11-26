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

    def test_known_ratios(self):
        self.assertAlmostEqual(cc.ratio("#000000", "#ffffff"), 21.0, places=2)
        self.assertAlmostEqual(cc.ratio("#777777", "#ffffff"), 4.48, places=2)
        self.assertEqual(cc.ratio("#123456", "#123456"), 1.0)

    def test_dark_inherits_light_tokens(self):
        t = cc.themes(":root { --a: #ffffff; --b: #000000; }\n"
                      "@media (prefers-color-scheme: dark) { :root { --a: #111111; } }")
        self.assertEqual(t["light"], {"a": "#ffffff", "b": "#000000"})
        self.assertEqual(t["dark"], {"a": "#111111", "b": "#000000"})

    def test_a_weak_border_fails(self):
        css = cc.CSS.read_text(encoding="utf-8").replace("--border: #7c857e;", "--border: #d3d8cf;")
        self.assertNotEqual(css, cc.CSS.read_text(encoding="utf-8"))
        with tempfile.NamedTemporaryFile("w", suffix=".css", delete=False) as f:
            f.write(css)
        self.addCleanup(pathlib.Path(f.name).unlink)
        proc = subprocess.run([sys.executable, str(SCRIPT), "--css", f.name],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 1)
        self.assertIn("FAIL light --border      on --card", proc.stdout)


if __name__ == "__main__":
    unittest.main()
