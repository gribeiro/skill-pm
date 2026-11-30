"""For tests about a knowledge base with nothing else in it: pm adds its
own setup page when a project is created (pmtool/kb_setup.py,
kb-starter-entry-on-setup); these tests remove and purge it first, so
what they count is only what they add. A purged page is not added again
by itself (only `pm kb setup` brings it back)."""

from pmtool import db, kb, kb_setup, text_mask


def drop_setup_page(conn=None, project="demo"):
    """Remove and purge pm's setup page of ``project`` (nothing when it
    has none). ``conn``: a connection (default: a new one, closed)."""
    own = conn is None
    if own:
        conn = db.connect()
    try:
        slug, _ = kb_setup.own_state(conn, project)
        if not slug:
            return None
        try:
            e = kb.get_entry(conn, project, slug)
        except KeyError:
            return None
        if not e["removed"]:
            kb.remove_entry(conn, project, slug, writer=text_mask.USER)
        kb.purge_entry(conn, project, slug, writer=text_mask.USER)
        return slug
    finally:
        if own:
            conn.close()
