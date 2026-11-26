"""pm-plugin.json loading and validation, and the version grammar."""

import json
import os
import unittest

from pmtool.plugins import manifest
from tests.test_plugin_support import PluginTestCase, make_plugin


class VersionTest(unittest.TestCase):
    def test_parse_version(self):
        self.assertEqual(manifest.parse_version("1.2.0"), (1, 2, 0))
        self.assertEqual(manifest.parse_version("3"), (3,))
        for bad in ("", "1.", "v1", "1.2-beta", "1..2", None, 1):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                manifest.parse_version(bad)

    def test_ranges(self):
        r = ">=0.2.0,<0.4"
        self.assertTrue(manifest.in_range("0.2.0", r))
        self.assertTrue(manifest.in_range("0.3.9", r))
        self.assertFalse(manifest.in_range("0.4", r))
        self.assertFalse(manifest.in_range("0.1.9", r))
        self.assertTrue(manifest.in_range("1.0", "==1"))  # missing parts are 0
        self.assertTrue(manifest.in_range("1.0.1", "!=1, >0.9"))
        self.assertFalse(manifest.in_range("2", "<=1.9.9"))
        self.assertTrue(manifest.in_range("1.10", ">1.9"))  # numeric, not text
        for bad in ("", "1.0", ">=", "=>1", ">=1,", "~1.0", ">=1.0-rc1"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                manifest.parse_range(bad)


FULL = {
    "manifest": 1,
    "name": "release-train",
    "version": "1.3.0",
    "description": "Batch reviewed tasks into scheduled release merges.",
    "pm": ">=0.2.0,<0.4",
    "api": 1,
    "entry": "release_train/__init__.py",
    "requires": {"hooks-bridge": ">=1.0"},
    "replaces": [],
    "default_enabled": False,
    "provides": {
        "commands": ["train"],
        "hooks": ["event:merge", "event:sprint_*", "before_merge"],
        "routes": [{"method": "GET", "path": "status"},
                   {"method": "POST", "path": "/depart/"},
                   {"method": "GET", "path": "tasks/{slug}"}],
        "static": ["train.js"],
        "css": ["train.css"],
        "model_runners": [],
        "test_runners": ["pytest-summary"],
    },
    "settings": {
        "window": {"type": "string", "default": "17:00", "scope": "project",
                   "description": "Daily departure time (local)"},
        "hold_p0": {"type": "boolean", "default": True},
        "max_open": {"type": "integer", "default": 5, "minimum": 1,
                     "maximum": 50},
        "mode": {"type": "string", "enum": ["warn", "block"],
                 "default": "warn"},
    },
}


class ManifestTest(PluginTestCase):
    def write(self, name="release-train", data=None, files=None, **kw):
        data = dict(FULL if data is None else data)
        data.update(kw)
        files = {"release_train/__init__.py": "def setup(api): pass\n",
                 "static/train.js": "export function mount() {}\n",
                 "static/train.css": ".plugin-release-train {}\n",
                 **(files or {})}
        return make_plugin(self.tmp, name, files=files,
                           raw=json.dumps(data))

    def errors(self, root, **kw):
        with self.assertRaises(manifest.ManifestError) as cm:
            manifest.load(root, **kw)
        return " | ".join(cm.exception.errors)

    def test_full_manifest(self):
        root = self.write()
        m = manifest.load(root, origin="user", pm_version="0.2.0")
        self.assertEqual(m.name, "release-train")
        self.assertEqual(m.root, root)
        self.assertEqual(m.package_dir, os.path.join(root, "release_train"))
        self.assertEqual(m.requires, {"hooks-bridge": ">=1.0"})
        self.assertEqual(m.route_keys, {("GET", "status"), ("POST", "depart"),
                                        ("GET", "tasks/{slug}")})
        self.assertEqual(m.provides["model_runners"], [])
        self.assertIn("commands: train", m.summary())
        self.assertEqual(m.warnings, [])
        # Loading from the JSON file path works too.
        self.assertEqual(manifest.load(os.path.join(root, "pm-plugin.json"),
                                       pm_version="0.3").name, m.name)

    def test_minimal_manifest(self):
        root = make_plugin(self.tmp, "tiny")
        m = manifest.load(root)
        self.assertIsNone(m.entry_path)
        self.assertEqual(m.provides["commands"], [])
        self.assertEqual(m.summary(), "nothing")

    def test_unknown_fields_warn(self):
        root = self.write(homepage="x", provides=dict(FULL["provides"],
                                                      panels=["x"]))
        m = manifest.load(root, pm_version="0.2.0")
        self.assertEqual(len(m.warnings), 2, m.warnings)

    def test_missing_and_bad_fields(self):
        root = make_plugin(self.tmp, "bad", raw=json.dumps(
            {"manifest": 1, "name": "bad", "version": "one",
             "description": "x" * 201, "pm": "0.2", "api": "1"}))
        errs = self.errors(root)
        for needle in ("invalid version 'one'", "description must be one line",
                       "pm: invalid version range", "api must be an integer"):
            self.assertIn(needle, errs)
        root = make_plugin(self.tmp, "empty", raw="{}")
        errs = self.errors(root)
        for f in ("manifest", "name", "version", "description", "pm", "api"):
            self.assertIn("missing required field %r" % f, errs)

    def test_not_json(self):
        root = make_plugin(self.tmp, "broken", raw="{not json")
        self.assertIn("not valid JSON", self.errors(root))
        root = make_plugin(self.tmp, "listy", raw="[]")
        self.assertIn("must be a JSON object", self.errors(root))
        self.assertIn("no pm-plugin.json", self.errors(self.tmp))

    def test_name_rules(self):
        root = make_plugin(self.tmp, "Bad_Name")
        self.assertIn("must match", self.errors(root))
        root = make_plugin(self.tmp, "alpha", dirname="beta")
        self.assertIn("must equal the directory name 'beta'",
                      self.errors(root))

    def test_unsupported_manifest_version(self):
        root = make_plugin(self.tmp, "future", manifest=2, wild="x")
        self.assertIn("manifest version 2 is not supported", self.errors(root))

    def test_entry_must_stay_inside(self):
        outside = os.path.join(self.tmp, "evil.py")
        with open(outside, "w") as f:
            f.write("def setup(api): pass\n")
        for entry, needle in (("../evil.py", "'..'"), (outside, "relative"),
                              ("missing.py", "does not exist"),
                              ("plugin.txt", "must be a .py file"),
                              (".hidden.py", "dotfile")):
            with self.subTest(entry=entry):
                root = make_plugin(self.tmp, "esc", entry=entry)
                self.assertIn(needle, self.errors(root))
        root = make_plugin(self.tmp, "link", entry="link.py")
        os.symlink(outside, os.path.join(root, "link.py"))
        self.assertIn("resolves outside", self.errors(root))

    def test_entry_required_for_python_provides(self):
        root = make_plugin(self.tmp, "noentry",
                           provides={"commands": ["hello"]})
        self.assertIn("entry is required when provides declares commands",
                      self.errors(root))
        # Static-only plugins need no entry.
        root = make_plugin(self.tmp, "skin", provides={"css": ["a.css"]},
                           files={"static/a.css": ""})
        self.assertEqual(manifest.load(root).provides["css"], ["a.css"])

    def test_provides_shapes(self):
        cases = [
            ({"commands": "hello"}, "provides.commands must be a list"),
            ({"commands": ["Hello"]}, "invalid name 'Hello'"),
            ({"commands": ["a", "a"]}, "provides.commands has duplicates"),
            ({"hooks": ["after_merge"]}, "unknown hook 'after_merge'"),
            ({"hooks": ["event:Merge"]}, "invalid event glob"),
            ({"routes": [{"method": "DELETE", "path": "x"}]}, "method must be"),
            ({"routes": [{"method": "GET", "path": "../x"}]},
             "invalid route path"),
            ({"routes": [{"method": "GET", "path": "a"},
                         {"method": "GET", "path": "/a"}]}, "duplicate GET a"),
            ({"routes": ["GET a"]}, "each route is {method, path}"),
            ({"static": ["missing.js"]}, "static/missing.js does not exist"),
            ({"static": ["../plugin.py"]}, "'..'"),
            ({"css": ["x.js"]}, "must end with .css"),
            ({"model_runners": ["agent"]}, "'agent' is a built-in runner"),
            ({"test_runners": ["Bad Name"]}, "invalid name"),
        ]
        for provides, needle in cases:
            with self.subTest(provides=provides):
                root = make_plugin(self.tmp, "prov", code="", provides=provides)
                self.assertIn(needle, self.errors(root))

    def test_requires_and_replaces(self):
        root = make_plugin(self.tmp, "deps", requires={"deps": ">=1"})
        self.assertIn("can't require itself", self.errors(root))
        root = make_plugin(self.tmp, "deps", requires={"other": "1.0"})
        self.assertIn("requires.other: invalid version range",
                      self.errors(root))
        root = make_plugin(self.tmp, "deps", requires=["other"])
        self.assertIn("requires must be an object", self.errors(root))
        root = make_plugin(self.tmp, "deps", replaces="other")
        self.assertIn("replaces must be a list", self.errors(root))
        root = make_plugin(self.tmp, "deps", replaces=["deps"])
        self.assertIn("can't replace itself", self.errors(root))
        root = make_plugin(self.tmp, "deps", default_enabled="yes")
        self.assertIn("default_enabled must be true or false",
                      self.errors(root))

    def test_settings_schema(self):
        long_name = "a" * 30
        root = make_plugin(self.tmp, long_name, settings={
            "k" * 32: {"type": "string"}})
        self.assertIn("is longer than 64 characters", self.errors(root))
        cases = [
            ({"Bad": {"type": "string"}}, "key must be"),
            ({"k" * 33: {"type": "string"}}, "key must be"),
            ({"a": {"type": "date"}}, "type must be one of"),
            ({"a": {"type": "integer"}}, "needs a default"),
            ({"a": {"type": "integer", "default": "5"}}, "default does not fit"),
            ({"a": {"type": "integer", "default": 0, "minimum": 1}},
             "must be >= 1"),
            ({"a": {"type": "string", "enum": ["x"], "default": "y"}},
             "must be one of"),
            ({"a": {"type": "string", "max_length": -1}}, "max_length must be"),
            ({"a": {"type": "boolean", "default": True, "minimum": 1}},
             "minimum only applies"),
            ({"a": {"type": "string", "scope": "team"}}, "scope must be"),
            ({"a": "string"}, "must be an object"),
        ]
        for settings, needle in cases:
            with self.subTest(settings=settings):
                root = make_plugin(self.tmp, "conf", settings=settings)
                self.assertIn(needle, self.errors(root))
        root = make_plugin(self.tmp, "conf", settings={
            "a": {"type": "string", "default": "", "widget": "x"}})
        self.assertEqual(manifest.load(root).warnings,
                         ["settings.a: unknown field 'widget' ignored"])

    def test_check_setting(self):
        spec = {"type": "integer", "default": 5, "minimum": 1, "maximum": 50}
        self.assertEqual(manifest.check_setting("n", spec, 7), 7)
        for bad in (0, 51, True, 2.5, "3"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                manifest.check_setting("n", spec, bad)
        self.assertEqual(manifest.check_setting(
            "x", {"type": "number"}, 2.5), 2.5)
        with self.assertRaises(ValueError):
            manifest.check_setting("s", {"type": "string", "max_length": 2},
                                   "abc")

    def test_compatibility(self):
        root = self.write()
        with self.assertRaises(manifest.IncompatibleError) as cm:
            manifest.load(root, pm_version="0.4.0")
        self.assertIn("needs pm >=0.2.0,<0.4, this is pm 0.4.0",
                      str(cm.exception))
        self.assertEqual(cm.exception.manifest.name, "release-train")
        root = self.write(api=2)
        with self.assertRaises(manifest.IncompatibleError) as cm:
            manifest.load(root, pm_version="0.2.0")
        self.assertIn("plugin API 2", str(cm.exception))
        # compat=False skips the check; the default uses pmtool.__version__.
        self.assertEqual(manifest.load(root, compat=False).api, 2)
        root = make_plugin(self.tmp, "future-pm", pm=">=99")
        with self.assertRaises(manifest.IncompatibleError):
            manifest.load(root)

    def test_errors_are_all_reported(self):
        root = make_plugin(self.tmp, "many", version="x", api="y",
                           provides={"hooks": ["nope"]})
        with self.assertRaises(manifest.ManifestError) as cm:
            manifest.load(root)
        self.assertGreaterEqual(len(cm.exception.errors), 3)
        self.assertIn("pm-plugin.json", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
