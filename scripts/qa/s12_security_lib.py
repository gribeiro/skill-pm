"""QA Sprint 12 (qa-s12-security): attack the new masking rules and the
board write token.

Used by tests/qa/test_security_s12.py; ``python3 scripts/qa/s12_security_lib.py``
prints the masking matrix (case id, expected, actual) as JSON.

Fake keys are built at run time from fragments (scripts/qa/s11_secrets_lib.py
``make``/``rand``), so no file holds a complete key literal. The masking
cases call ``pmtool.text_mask`` / ``pmtool.transcript_mask`` of this checkout
in-process (no DB); the identifier, CLI and board cases run ``bin/pm`` and
``pm serve --port 0`` under a temp PM_DB / PM_HOME / HOME (``s11_secrets_lib
.World``). Standard library only.
"""

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(
    __file__))))
for _p in (ROOT, os.path.join(ROOT, "scripts", "qa")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import s11_secrets_lib as s11  # noqa: E402
from pmtool import text_mask, transcript_mask  # noqa: E402

rand, make = s11.rand, s11.make
ALNUM, B64, URLSAFE = s11.ALNUM, s11.B64, s11.URLSAFE
UPPER, DIGITS = s11.UPPER, s11.DIGITS

# Word fragments (no secret-looking literal in this file).
PASSWORD = "pass" + "word"
SECRET = "sec" + "ret"
TOKEN = "tok" + "en"


def pw(tag, n=24):
    """A random-looking password value."""
    return rand("s12/" + tag, n)


def sk_ant(tag):
    return make("sk-ant", "s12/" + tag)


def insert(key, at, ch):
    return key[:at] + ch + key[at:]


# ------------------------------------------------------------ text cases
#
# Each case: (id, text, probes, expect) where expect is "masked" (no probe
# may survive text_mask.mask_text) or "kept" (the text must come back
# unchanged: over-masking checks). ``where`` defaults to task text.

def text_cases():
    out = []

    def add(cid, text, probes, expect="masked", note=""):
        out.append({"id": cid, "text": text, "probes": probes,
                    "expect": expect, "note": note})

    # --- password assignments: separators, quoting, names
    v = pw("assign")
    seps = {
        "eq": "DB_" + PASSWORD.upper() + "=" + v,
        "colon": "db_" + PASSWORD + ": " + v,
        "export": "export DB_" + PASSWORD.upper() + "=\"" + v + "\"",
        "toml": PASSWORD + " = \"" + v + "\"",
        "yaml-quoted": "  " + PASSWORD + ": '" + v + "'",
        "json": json.dumps({PASSWORD: v}),
        "fat-arrow": "'" + PASSWORD + "' => '" + v + "'",
        "fat-arrow-bare": PASSWORD + " => " + v,
        "walrus": PASSWORD + " := \"" + v + "\"",
        "backticks": PASSWORD + "=`" + v + "`",
        "yaml-5-spaces": PASSWORD + ":     " + v,
        "yaml-tab-indent-value": PASSWORD + ":\t\t" + v,
        "yaml-next-line": PASSWORD + ":\n  " + v,
        "yaml-block": PASSWORD + ": |\n  " + v,
        "xml": "<" + PASSWORD + ">" + v + "</" + PASSWORD + ">",
        "cli-flag": "mysql --" + PASSWORD + "=" + v + " -h db",
        "cli-flag-space": "mysql --" + PASSWORD + " " + v + " -h db",
        "cli-short": "mysql -u root -p" + v,
        "ini-semicolon": PASSWORD.upper() + "=" + v + ";",
        "crlf": "DB_" + PASSWORD.upper() + "=" + v + "\r\nX=1",
        "set-cmd": "set " + PASSWORD + "=" + v,
        "header-like": "X-" + SECRET.capitalize() + ": " + v,
        "python-kw": "connect(" + PASSWORD + "='" + v + "')",
        "dict-sq": "{'" + PASSWORD + "': '" + v + "'}",
        "spaces-around-colon-json": "{\"" + PASSWORD + "\" :  \"" + v + "\"}",
        "uppercase-name": PASSWORD.upper() + "=" + v,
        "camel": "dbPass" + "word=" + v,
    }
    for name, text in seps.items():
        # a value of its own per case (so a leak is attributable)
        own = pw("assign-" + name)
        add("assign-" + name, text.replace(v, own), [own])
    names = {
        "pass": "DB_PASS=", "pwd": "PWD=", "passwd": "passwd=",
        "secret_key": SECRET + "_key=", "client_secret": "client_" + SECRET +
        "=", "api_key": "api_key=", "api-key-dash": "api-key=",
        "API-KEY-upper": "API-KEY=", "apiKey": "apiKey=",
        "passphrase": "pass" + "phrase=", "auth": "auth=",
        "auth_token": "auth_" + TOKEN + "=", "access-token": "access-" +
        TOKEN + "=", "private-key": "private-key=", "pin": "pin=",
        "credential": "credential=", "MYSQL_ROOT_PASSWORD": "MYSQL_ROOT_" +
        PASSWORD.upper() + "=", "session_cookie": "session_cookie=",
        "signing_key": "signing_key=", "encryption_key": "encryption_key=",
        "master_key": "master_key=", "webhook-secret": "webhook-" + SECRET +
        "=",
    }
    for name, prefix in names.items():
        val = pw("name-" + name)
        add("name-" + name, prefix + val, [val])
    # --- invisible characters inside a provider key
    k, probes = sk_ant("invis")
    invis = {
        "zwsp": "\u200b", "zwnj": "\u200c", "zwj": "\u200d",
        "word-joiner": "\u2060", "bom": "\ufeff", "soft-hyphen": "\u00ad",
        "lrm": "\u200e", "rlo": "\u202e", "combining-acute": "\u0301",
        "cgj": "\u034f", "vs16": "\ufe0f", "vs1": "\ufe00",
        "hangul-filler": "\u3164", "halfwidth-hangul-filler": "\uffa0",
        "mongolian-vs": "\u180e", "tag-space": "\U000e0020",
        "nbsp": "\u00a0", "narrow-nbsp": "\u202f", "ideographic-space":
        "\u3000", "braille-blank": "\u2800",
    }
    for name, ch in invis.items():
        own, _ = sk_ant("invis-" + name)
        key = insert(own, 20, ch)
        # the probes: the part after the insertion
        add("invis-" + name, "key " + key, [own[21:37], own[-16:]])
    # a zero-width space every 8 characters
    many = "".join(c + ("\u200b" if i % 8 == 7 else "")
                   for i, c in enumerate(k))
    add("invis-zwsp-every-8", many, [k[40:56]])
    # a combining grapheme joiner every 6 characters (each part too short)
    k6, _ = sk_ant("invis-cgj-every-6")
    many = "".join(c + ("\u034f" if i % 6 == 5 else "")
                   for i, c in enumerate(k6))
    add("invis-cgj-every-6", many, [k6[40:56]])
    # --- look-alikes / width / case
    add("fullwidth-sk-ant", "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~"
                                     else c for c in k), [k[20:36]],
        note="full-width ASCII (NFKC folds it)")
    s = rand("s12/ghp-case", 36)
    add("ghp-uppercase-prefix", "GH" + "P_" + s, [s[:14]],
        note="prefix upper-cased: not a valid token, informational")
    add("html-entity-in-key", k[:10] + "&#45;" + k[10:], [k[30:46]])
    add("percent-encoded-key", "".join("%%%02X" % ord(c) for c in k),
        [k[20:36]], note="every character percent-encoded")
    add("url-encoded-in-query", "https://x.example/cb?" + TOKEN + "=" +
        k.replace("-", "%2D"), [k[20:36]])
    add("json-u-escape", json.dumps(k[:12] + "\u200b" + k[12:])[1:-1],
        [k[20:36]], note="JSON \\u200b escape inside the key")
    add("backslash-newline", k[:30] + "\\\n" + k[30:], [k[40:56]])
    add("key-split-newline", k[:44] + "\n" + k[44:], [k[50:66]],
        note="a terminal wrap: second half alone")
    add("key-split-crlf", k[:44] + "\r\n" + k[44:], [k[50:66]])
    # --- URL credentials
    p = pw("urlpw", 20)
    add("url-pass-with-slash", "postgres://app:" + p[:10] + "/" + p[10:] +
        "@db.example.com/app", [p[:10], p[10:]])
    add("url-pass-with-percent", "postgres://app:" + p[:10] + "%2F" + p[10:] +
        "@db.example.com/app", [p[:10], p[10:]])
    add("url-pass-with-at", "mongodb+srv://app:" + p[:10] + "@" + p[10:] +
        "@cluster.example.net/db", [p[10:]])
    add("url-pass-no-scheme", "app:" + p + "@db.example.com:5432", [p],
        note="user:pass@host without a scheme")
    add("url-pass-upper-scheme", "HTTPS://app:" + p + "@h.example.com/",
        [p])
    add("url-token-fragment", "https://app.example.com/#access_" + TOKEN +
        "=" + p + "&x=1", [p], note="OAuth implicit flow fragment")
    add("url-token-semicolon", "https://h.example.com/a;" + TOKEN + "=" + p,
        [p])
    add("url-x-amz-signature", "https://b.s3.amazonaws.com/o?X-Amz-"
        "Signature=" + rand("s12/sig", 64, "0123456789abcdef"),
        [rand("s12/sig", 64, "0123456789abcdef")[:20]])
    # --- AWS
    akia, _ = make("akia", "s12/aws1")
    sec = rand("s12/aws-sec", 40, B64)
    add("aws-dash-name", "aws-" + SECRET + "-access-key: " + sec,
        [sec[:16]])
    add("aws-env-export", "export AWS_" + SECRET.upper() + "_ACCESS_KEY=" +
        sec, [sec[:16]])
    add("aws-json", json.dumps({"AccessKeyId": akia,
                                SECRET.capitalize() + "AccessKey": sec}),
        [sec[:16]])
    add("aws-cli-config-far", "aws_access_key_id = " + akia + "\n" +
        "\n".join("# filler line %03d ........................." % i
                  for i in range(10)) + "\naws_" + SECRET +
        "_access_key = " + sec, [sec[:16]],
        note="id and secret more than 300 chars apart, secret named")
    add("aws-secret-alone-unnamed", "creds: " + sec, [sec[:16]],
        note="40 b64 chars, no name, no id: not expected to be caught")
    # --- Stripe / GitLab / others
    st = rand("s12/stripe-r", 24)
    add("stripe-restricted", "rk" + "_live_" + st, [st])
    add("stripe-test", "sk" + "_test_" + st, [st])
    add("stripe-webhook", "wh" + "sec_" + rand("s12/whsec", 32), [
        rand("s12/whsec", 32)], note="Stripe webhook signing secret")
    add("glpat-short-19", "gl" + "pat-" + rand("s12/glpat19", 19, URLSAFE),
        [rand("s12/glpat19", 19, URLSAFE)],
        note="19 chars: below the rule's 20")
    add("gitlab-deploy", "gl" + "dt-" + rand("s12/gldt", 20, URLSAFE),
        [rand("s12/gldt", 20, URLSAFE)], note="GitLab deploy token")
    add("gitlab-runner", "glr" + "t-" + rand("s12/glrt", 20, URLSAFE),
        [rand("s12/glrt", 20, URLSAFE)], note="GitLab runner token")
    add("ghs-token", "gh" + "s_" + rand("s12/ghs", 36), [rand("s12/ghs",
                                                             36)[:14]])
    add("gho-token", "gh" + "o_" + rand("s12/gho", 36), [rand("s12/gho",
                                                             36)[:14]])
    add("openai-svcacct", "sk-" + "svcacct-" + rand("s12/svc", 48),
        [rand("s12/svc", 48)[:16]])
    add("anthropic-admin", "sk-" + "ant-" + "admin01-" + rand(
        "s12/adm", 86, URLSAFE) + "AA", [rand("s12/adm", 86, URLSAFE)[:16]])
    # --- PEM
    lines, body = s11.pem_lines("s12/pem1")
    add("pem-one-line-alone", body[3], [body[3][8:28]],
        note="a single 64-char body line: not expected to be caught")
    add("pem-two-lines-crlf", body[3] + "\r\n" + body[4], [body[3][8:28],
                                                          body[4][8:28]])
    add("pem-two-lines-indented-4", "    " + body[3] + "\n    " + body[4],
        [body[3][8:28]])
    add("pem-two-lines-quoted", "\"" + body[3] + "\\n\" +\n\"" + body[4] +
        "\\n\"", [body[3][8:28]], note="key lines in a string literal")
    add("pem-escaped-newlines", "\"" + "\\n".join(lines) + "\"",
        [body[5][8:28]], note="a whole PEM as one JSON string (\\n)")
    add("pem-lowercase-begin", "\n".join([lines[0].lower()] + lines[1:]),
        [body[5][8:28]])
    add("pem-spaces-in-marker", "\n".join(
        [lines[0].replace("BEGIN ", "BEGIN  ")] + lines[1:]),
        [body[5][8:28]])
    # --- splitting across fields is a CLI case (see world cases)
    # --- over-masking: ordinary text that must be kept as written
    keep = {
        "sha40": "commit " + rand("s12/sha", 40, "0123456789abcdef"),
        "uuid": "session 3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b",
        "prose-password": "Reset the " + PASSWORD + " flow: users who "
        "forget their " + PASSWORD + " get an email.",
        "password-field-doc": "The " + PASSWORD + " field must be at least "
        "12 characters.",
        "token-count": TOKEN + "_count=1234567",
        "token-limit": "max_" + TOKEN + "s: 200000",
        "timestamp-after-token-name": TOKEN + "_expires_at: "
        "2026-11-27T10:37:22Z",
        "date-after-password-name": PASSWORD + "_changed: 2026-11-27",
        "sha-after-token-name": "fix " + TOKEN + "-refresh: " +
        rand("s12/sha2", 40, "0123456789abcdef")[:12],
        "uuid-after-secret-name": SECRET + "_id: "
        "3f2a9c1e-7b4d-4e8a-9f10-2c3d4e5f6a7b",
        "k8s-secret-name": SECRET + "Name: web-tls-cert-2026",
        "env-ref": PASSWORD.upper() + "=${DB_PASS}",
        "path": TOKEN + "_file=/run/" + SECRET + "s/db.txt",
        "module-path": SECRET + "_backend: pmtool.secrets.FileStore",
        "pm-db": "PM_DB=/tmp/x CHECK_JOBS=4",
        "function-call": PASSWORD + " = get" + PASSWORD + "(prompt)",
        "semver": TOKEN + "izer==0.15.2",
        "base64-image-76": "\n".join(rand("s12/img%d" % i, 76, B64)
                                     for i in range(6)),
        "long-slug-text": "see fix-" + TOKEN + "-refresh-for-oauth2-"
        "clients-in-sprint-12",
        "css-hex": "color: #1a2b3c; " + TOKEN + "-color: #4d5e6f",
        "camel-word-value": PASSWORD + "Policy: MinLength12Chars",
        "go-test-name": "TestTokenRefresh2026Expiry",
        "hash-in-prose": "the " + TOKEN + " is hashed as sha256 "
        "(9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08)",
    }
    for name, text in keep.items():
        add("keep-" + name, text, [], "kept")
    return out


_FILLERS = {"ㅤ", "ﾠ", "ᅟ", "ᅠ", "⠀"}


def visible(text):
    """``text`` as a reader sees it: invisible format characters (Cf),
    combining marks (Mn), variation selectors and blank fillers removed,
    then NFKC (full-width letters read as ASCII). A probe found here is a
    key someone can read off the screen."""
    import unicodedata
    out = []
    for ch in text:
        cat = unicodedata.category(ch)
        if cat in ("Cf", "Mn", "Me") or ch in _FILLERS:
            continue
        out.append(ch)
    return unicodedata.normalize("NFKC", "".join(out))


def leaks(probes, got):
    """Probes found in ``got`` as stored, or as a reader sees it."""
    seen = visible(got)
    return [p for p in probes if p and (p in got or p in seen)]


def run_text_case(c, masker="text"):
    """(result_text, leaked_probes, changed)"""
    t = c["text"]
    if masker == "text":
        got = text_mask.mask_text(t)
    else:
        got = str(transcript_mask.mask(t))
    return got, leaks(c["probes"], got), got != t


def matrix(masker="text"):
    rows = []
    for c in text_cases():
        got, leaked, changed = run_text_case(c, masker)
        if c["expect"] == "masked":
            ok = not leaked
        else:
            ok = not changed
        rows.append({"id": c["id"], "expect": c["expect"], "ok": ok,
                     "leaked": len(leaked), "changed": changed,
                     "note": c["note"],
                     "kinds": text_mask.kinds(c["text"])})
    return rows


# ------------------------------------------------------------ the board

import re  # noqa: E402
import socket  # noqa: E402
import subprocess  # noqa: E402

TOKEN_RE = re.compile(r'<meta name="pm-write-token" content="([^"]+)">')


class Server:
    """``pm serve --port 0`` under the World's temp env, its stderr (the
    access log) in a file so a long run never blocks on a full pipe."""

    def __init__(self, world, n=0):
        self.w = world
        self.log = os.path.join(world.tmp, "serve-%d.log" % n)
        e = dict(world.env)
        e["PM_AGENT"] = s11.AGENT_NAME
        self.logf = open(self.log, "w")
        self.p = s11.proc_guard.popen(
            [sys.executable, s11.PM, "serve", "--port", "0"], cwd=world.repo,
            env=e, stdout=subprocess.PIPE, stderr=self.logf, text=True)
        line = self.p.stdout.readline()
        m = re.search(r"http://127\.0\.0\.1:(\d+)", line)
        if not m:
            raise AssertionError("pm serve said %r" % line)
        self.port = int(m.group(1))
        if self.port == 8765:
            raise AssertionError("refusing to talk to port 8765")
        self.origin = "http://127.0.0.1:%d" % self.port
        self.host = "127.0.0.1:%d" % self.port

    def stop(self):
        if self.p is None:
            return
        self.p.terminate()
        try:
            out, _ = self.p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            self.p.kill()
            out, _ = self.p.communicate()
        self.stdout = out or ""
        self.logf.close()
        self.p = None

    def log_text(self):
        self.logf.flush()
        with open(self.log, encoding="utf-8", errors="replace") as f:
            return f.read() + getattr(self, "stdout", "")

    # ---- requests
    def raw(self, data, timeout=30):
        """Send ``data`` (bytes) as is; (status, [(name, value)], body)."""
        s = socket.create_connection(("127.0.0.1", self.port),
                                     timeout=timeout)
        try:
            s.sendall(data)
            buf = b""
            while True:
                try:
                    chunk = s.recv(65536)
                except socket.timeout:
                    break
                if not chunk:
                    break
                buf += chunk
                if _complete(buf):
                    break
        finally:
            s.close()
        return parse_response(buf)

    def request(self, method, path, headers=None, body=None, host=True,
                version="HTTP/1.1"):
        """A request with exactly ``headers`` (a list of (name, value); a
        Host header for this server first unless ``host`` is False or a
        string), ``Connection: close`` and Content-Length for ``body``."""
        lines = ["%s %s %s" % (method, path, version)]
        if host is True:
            lines.append("Host: " + self.host)
        elif host:
            lines.append("Host: " + host)
        for k, v in headers or []:
            lines.append("%s: %s" % (k, v) if k is not None else v)
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        if isinstance(body, str):
            body = body.encode("utf-8")
        if body is not None:
            lines.append("Content-Length: %d" % len(body))
        lines.append("Connection: close")
        data = ("\r\n".join(lines) + "\r\n\r\n").encode("latin-1")
        return self.raw(data + (body or b""))

    def get(self, path, headers=None, **kw):
        return self.request("GET", path, headers, **kw)

    def token(self):
        st, _, body = self.get("/")
        m = TOKEN_RE.search(body.decode("utf-8", "replace"))
        if st != 200 or not m:
            raise AssertionError("no token on the page (%s)" % st)
        return m.group(1)

    def write(self, method, path, body=None, token=None, origin=True,
              ctype="application/json", extra=None):
        h = []
        if origin is True:
            h.append(("Origin", self.origin))
        elif origin:
            h.append(("Origin", origin))
        if token is not None:
            h.append(("X-PM-Token", token))
        if body is not None and ctype:
            h.append(("Content-Type", ctype))
        h += extra or []
        return self.request(method, path, h, body)


def _complete(buf):
    head, sep, body = buf.partition(b"\r\n\r\n")
    if not sep:
        return False
    m = re.search(rb"(?im)^content-length:\s*(\d+)", head)
    return bool(m) and len(body) >= int(m.group(1))


def parse_response(buf):
    head, _, body = buf.partition(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    m = re.match(r"HTTP/\d\.\d (\d{3})", lines[0] if lines else "")
    status = int(m.group(1)) if m else 0
    headers = []
    for ln in lines[1:]:
        k, _, v = ln.partition(":")
        headers.append((k.strip().lower(), v.strip()))
    return status, headers, body


def header(headers, name):
    name = name.lower()
    return [v for k, v in headers if k == name]


# Values for the <name> segments of the route table.
FILL = {"project": s11.PROJECT, "slug": "s12-a", "other": "s12-b",
        "id": "1", "sprint": "Sprint 1", "kind": "task", "ref": "s12-a",
        "plugin": "hello"}


def fill(route):
    """The concrete /api/ path of ``route`` (a routes.Route)."""
    segs = []
    for s in route.segments:
        if s.startswith("<") and s.endswith(">"):
            name = s[1:-1]
            if name == "name":
                name = {"models": "s12-model", "plugins": "hello",
                        "projects": s11.PROJECT}.get(route.segments[0],
                                                     "x")
                segs.append(name)
                continue
            segs.append(FILL.get(name, "x"))
        else:
            segs.append(s)
    import urllib.parse
    return "/api/" + "/".join(urllib.parse.quote(s, safe="") for s in segs)


def build_board_world(w):
    """A small store with one of everything the write routes act on, and
    the hello example plugin installed and enabled by the user."""
    w.make_repo()
    w.pm("project", "set", "--base", "main", "--test-cmd", "true")
    w.pm("sprint", "add", "Sprint 1")
    w.pm("sprint", "start", "Sprint 1")
    w.pm("task", "add", "s12-a", "Task A", "--sprint", "Sprint 1")
    w.pm("task", "add", "s12-b", "Task B")
    w.pm("comment", "add", "s12-a", "--author", "worker", "a comment")
    w.pm("model", "add", "s12-model", "--provider", "openai-compatible",
         "--model-id", "m1")
    w.pm("view", "add", "mine", "--definition", json.dumps({"pri": ["P0"]}))
    w.pm("triage", "add", "Triage one", "--detail", "x")
    w.pm("milestone", "add", "M1")
    w.pm("sprint", "update", "--health", "on-track", "--text", "fine")
    w.run(["plugin", "add", os.path.join(s11.ROOT, "examples", "plugins",
                                         "hello"), "--enable"], agent=False)
    return w


def db_state(w):
    """Every text and number cell of every table, as a set (for 'nothing
    changed' checks)."""
    import sqlite3
    conn = sqlite3.connect(w.db)
    out = set()
    try:
        for (t,) in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"):
            for row in conn.execute("SELECT rowid, * FROM %s" % t):
                out.add((t,) + tuple(row))
    finally:
        conn.close()
    return out


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "text"
    rows = matrix(which)
    for r in rows:
        print("%-5s %-8s %-40s %s %s" % ("ok" if r["ok"] else "FAIL",
                                         r["expect"], r["id"],
                                         ",".join(r["kinds"]), r["note"]))
    print(json.dumps({"fail": [r["id"] for r in rows if not r["ok"]]}))
