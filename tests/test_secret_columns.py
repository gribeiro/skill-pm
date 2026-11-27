"""Every column of every table says how a secret in it is stopped
(pmtool/secret_columns.py): masked text, a refused identifier, or opaque.
A migration that adds a column fails here until it is classified."""
import importlib
import inspect
import os
import tempfile
import unittest
from unittest import mock

from pmtool import db, secret_columns as sc


class SchemaCoverage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {
            "PM_DB": os.path.join(tmp.name, "pm.db")})
        env.start()
        self.addCleanup(env.stop)
        self.conn = db.connect()      # migrated to the current schema
        self.addCleanup(self.conn.close)

    def schema(self):
        out = {}
        for (t,) in self.conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"):
            if t in sc.INTERNAL:
                continue
            out[t] = [r[1] for r in self.conn.execute(
                'PRAGMA table_info("%s")' % t)]
        return out

    def test_every_column_is_classified(self):
        schema = self.schema()
        missing = ["%s.%s" % (t, c) for t, cols in schema.items()
                   for c in cols if c not in sc.COLUMNS.get(t, {})]
        self.assertEqual(missing, [], "classify these in "
                         "pmtool/secret_columns.COLUMNS: text (masked), "
                         "identifier (refused) or opaque")
        stale = ["%s.%s" % (t, c) for t, cols in sc.COLUMNS.items()
                 for c in cols if c not in schema.get(t, ())]
        self.assertEqual(stale, [])

    def test_classes_and_notes(self):
        for t, cols in sc.COLUMNS.items():
            for c, (kind, note) in cols.items():
                with self.subTest(column="%s.%s" % (t, c)):
                    self.assertIn(kind, (sc.TEXT, sc.IDENT, sc.OPAQUE))
                    self.assertTrue(note)
        for t, c in sc.JSON:
            self.assertIn(c, sc.COLUMNS[t])

    def test_text_columns_are_masked_where_written(self):
        # A text column's note names the function that masks it; that
        # function is registered in text_mask.WRITERS (or masks always).
        from pmtool import text_mask
        for t, cols in sc.COLUMNS.items():
            for c, (kind, note) in cols.items():
                if kind != sc.TEXT or "always" in note:
                    continue
                first, *more = note.split(" (")[0].split(", ")
                mod = first.rsplit(".", 1)[0]
                for fn in [first] + [mod + "." + m for m in more]:
                    with self.subTest(column="%s.%s" % (t, c), fn=fn):
                        self.assertIn("pmtool." + fn, text_mask.WRITERS)

    def test_external_sources_mask_on_read(self):
        for what, ref in sc.EXTERNAL.items():
            mod, fn = ref.rsplit(".", 1)
            src = inspect.getsource(getattr(importlib.import_module(mod),
                                            fn))
            with self.subTest(source=what):
                self.assertIn("text_mask.mask_text(", src)


if __name__ == "__main__":
    unittest.main()
