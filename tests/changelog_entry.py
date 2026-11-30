"""A feature's changelog text for its tests: ``entry(SLUG)``.

``changes/<slug>.md`` while the change waits for a release, the whole
CHANGELOG.md once ``scripts/release.py`` moved it there
(``scripts/changelog.py``'s ``entry()``). A test that opened its fragment
directly would fail on the release commit."""
import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    "_changelog_script", os.path.join(ROOT, "scripts", "changelog.py"))
_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_mod)


def entry(slug):
    return _mod.entry(slug, root=ROOT)
