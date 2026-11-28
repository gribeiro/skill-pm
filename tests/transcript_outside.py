"""Paths outside the transcript roots, wherever the checkout and the temp
folder are.

The transcript tests used the checkout's README.md as "a file outside the
roots" and ``self.dir + "/../" * 6`` as a traversal out of them. Both
depend on the location: a checkout under ``/private/tmp`` (an allowed
root) is inside, and a deep ``TMPDIR`` keeps six ``..`` inside the temp
folder. tests/test_transcript_locations.py runs both modules that way.
"""

import os
import sys
import unittest

from pmtool import transcripts

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def outside_file(roots=None):
    """A readable regular file outside every allowed root (resolved), or
    SkipTest when there is none on this machine. The tests only check it is
    refused, so it is never read."""
    roots = transcripts.allowed_roots() if roots is None else roots
    for cand in (os.path.join(ROOT, "README.md"), "/etc/passwd", "/etc/hosts",
                 os.__file__, sys.executable):
        real = os.path.realpath(cand)
        if os.path.isfile(real) and not transcripts._inside(real, roots):
            return real
    raise unittest.SkipTest("no readable file outside the transcript roots")


def traversal(start, target="etc/passwd"):
    """``start`` followed by enough ``..`` to reach the file system's root
    from it (one more than its depth), then ``target``."""
    depth = os.path.realpath(start).count(os.sep) + 1
    return start + "/.." * depth + "/" + target
