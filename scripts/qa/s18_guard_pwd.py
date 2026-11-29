"""QA Sprint 18 shim: run pm from a checkout with the password database's
home replaced, so a FAKE home plays the user's real one when ``$HOME``
points elsewhere (an agent that changed ``HOME``).

    python3 s18_guard_pwd.py <fake pw home> <checkout> pm-args...

Only ``pwd.getpwuid``/``getpwnam`` are wrapped; everything else is the
code under test. Used by scripts/qa/s18_guard_lib.py (Box.as_pw_home),
whose guard checks the environment first.
"""

import os
import pwd
import sys

fake, code = sys.argv[1], sys.argv[2]
_real_uid, _real_nam = pwd.getpwuid, pwd.getpwnam


def _swap(e):
    return pwd.struct_passwd((e.pw_name, e.pw_passwd, e.pw_uid, e.pw_gid,
                              e.pw_gecos, fake, e.pw_shell))


pwd.getpwuid = lambda uid: _swap(_real_uid(uid))
pwd.getpwnam = lambda name: _swap(_real_nam(name))
sys.argv = [os.path.join(code, "bin", "pm")] + sys.argv[3:]
sys.path.insert(0, code)
from pmtool.cli import main  # noqa: E402

sys.exit(main())
