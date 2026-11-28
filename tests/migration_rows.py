"""Compare a table's rows before and after an upgrade, on the columns the
older database had.

Migration tests used to compare whole rows (``SELECT *``) and listed the
columns later steps add, so every new ``tasks`` column meant editing seven
modules. Take a snapshot on the pre-upgrade connection; its columns come
from that database's own schema (``PRAGMA table_info``), so a column a
later migration adds is left out by itself::

    snap = migration_rows.take(old, "tasks", order="id")
    old.close()
    conn = db.connect(path)
    self.assertEqual(migration_rows.now(conn, snap), snap.rows)
    self.assertIn("rank", migration_rows.added(conn, snap))
"""

import collections

Snapshot = collections.namedtuple("Snapshot", "table columns order rows")


def columns(conn, table):
    """``table``'s column names in ``conn``, in schema order."""
    return [r[1] for r in conn.execute("PRAGMA table_info(%s)" % table)]


def _select(conn, table, cols, order):
    sql = "SELECT %s FROM %s ORDER BY %s" % (
        ", ".join('"%s"' % c for c in cols), table, order)
    return [dict(zip(cols, r)) for r in conn.execute(sql)]


def take(conn, table, order="rowid"):
    """The rows of ``table`` as dicts of the columns it has now."""
    cols = columns(conn, table)
    if not cols:
        raise AssertionError("no table %s" % table)
    return Snapshot(table, cols, order, _select(conn, table, cols, order))


def now(conn, snap):
    """The rows of ``snap``'s table in ``conn``, on ``snap``'s columns and
    in its order: equal to ``snap.rows`` when the upgrade kept them."""
    return _select(conn, snap.table, snap.columns, snap.order)


def added(conn, snap):
    """Columns ``conn``'s table has that ``snap``'s didn't."""
    return [c for c in columns(conn, snap.table) if c not in snap.columns]
