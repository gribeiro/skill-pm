"""scripts/logo.py: the four logo files are generated from the colour tokens
in app.css, and the committed files are exactly what it generates."""
import importlib.util
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "logo.py"
STATIC = ROOT / "pmtool" / "static"
NAMES = ["favicon.svg", "logo.svg", "logo-light.svg", "logo-dark.svg"]

_spec = importlib.util.spec_from_file_location("logo_script", SCRIPT)
logo = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logo)


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True,
                          text=True, timeout=60)


class LogoScriptTest(unittest.TestCase):
    def test_committed_files_are_the_generated_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = run("--write", "--out", tmp)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), sorted(NAMES))
            for name in NAMES:
                with self.subTest(file=name):
                    self.assertEqual((Path(tmp) / name).read_bytes(),
                                     (STATIC / name).read_bytes(),
                                     "%s differs from scripts/logo.py's output: "
                                     "run scripts/logo.py --write" % name)

    def test_check_passes_on_the_repo(self):
        proc = run("--check")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_check_fails_and_names_the_colours_when_a_token_changes(self):
        css = logo.contrast_check.CSS.read_text(encoding="utf-8")
        light = logo.tokens(css)["light"]["accent"]
        changed = re.sub(r"(--accent:\s*light-dark\()\s*#[0-9a-fA-F]+", r"\1#336699", css, count=1)
        self.assertNotEqual(changed, css)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "app.css"
            path.write_text(changed, encoding="utf-8")
            proc = run("--check", "--css", str(path))
            self.assertEqual(proc.returncode, 1, proc.stdout + proc.stderr)
            self.assertIn("favicon.svg: colours %s" % light, proc.stdout)
            self.assertIn("tokens give #369", proc.stdout)
            self.assertNotIn("logo-dark.svg", proc.stdout)  # its colours are unchanged
            self.assertIn("scripts/logo.py --write", proc.stdout)

    def test_check_reports_a_shape_change_and_a_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(run("--write", "--out", tmp).returncode, 0)
            fav = Path(tmp) / "favicon.svg"
            fav.write_bytes(fav.read_bytes().replace(b'rx="7"', b'rx="6"'))
            (Path(tmp) / "logo-dark.svg").unlink()
            proc = run("--check", "--out", tmp)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("favicon.svg: shapes or markup differ", proc.stdout)
            self.assertIn("logo-dark.svg: missing", proc.stdout)
            self.assertNotIn("logo.svg:", proc.stdout)

    def test_output_is_byte_stable(self):
        css = logo.contrast_check.CSS.read_text(encoding="utf-8")
        a, b = logo.generate(css), logo.generate(css)
        self.assertEqual(a, b)
        for name, data in a.items():
            with self.subTest(file=name):
                self.assertTrue(data.endswith(b"</svg>\n"))
                self.assertEqual(data.count(b"\n"), 1)

    def test_colours_come_from_the_tokens(self):
        colours = logo.tokens(":root { --accent: light-dark(#112233, #AABBCC);"
                              " --accent-fg: #FFFFFF; --fg: light-dark(#000, #eee); }")
        self.assertEqual(colours["light"], {"accent": "#123", "accent-fg": "#fff", "fg": "#000"})
        self.assertEqual(colours["dark"], {"accent": "#abc", "accent-fg": "#fff", "fg": "#eee"})
        light = logo.render("logo-light.svg", colours).decode()
        self.assertIn(".t{fill:#123}.f{stroke:#fff}.d{fill:#fff}.w{stroke:#000}", light)
        fav = logo.render("favicon.svg", colours).decode()
        self.assertIn(".t{fill:#123;fill:light-dark(#123,#abc)}", fav)
        self.assertNotIn(".w{", fav)

    def test_a_missing_token_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "--fg"):
            logo.tokens(":root { --accent: #123; --accent-fg: #fff; }")


if __name__ == "__main__":
    unittest.main()
