"""Fakes for the source recipes: an IMAP server on localhost, a script tool,
a guard that ends an ingest on any call it does not expect, and a stand-in
for the code listing's hard flags.

Nothing here reaches an account, the Notes or Calendar apps, the Keychain or
the network: the IMAP server listens on 127.0.0.1 only, the script tool is a
program in the test's temp folder, and the guard (a Python audit hook put in
front of the recipe's code) ends the ingest before it can start any other
program or connect anywhere else, and before it writes any file but /dev/null.
"""
import ast
import json
import os
from pathlib import Path
import re
import shutil
import socket
import ssl
import subprocess
import sys
import threading

ROOT = Path(__file__).resolve().parents[1]
RECIPES = ROOT / "docs" / "sources" / "recipes"
SAMPLES = RECIPES / "samples"
NAMES = ("notes-file-headings", "imap-folder", "apple-notes-folder", "apple-calendar",
         "export-file")
GUARD_EXIT = 97


def sample_input(name):
    return json.loads((SAMPLES / (name + ".json")).read_text(encoding="utf-8"))


def copy_recipe(name, folder, *, constants=None, guard=None, edit=None):
    """Copy a recipe's three files, replacing constant lines and adding a guard."""
    folder.mkdir(parents=True, exist_ok=True)
    source = RECIPES / name
    for filename in ("protocol.md", "source.json"):
        shutil.copyfile(source / filename, folder / filename)
    code = (source / "ingest.py").read_text(encoding="utf-8")
    for constant, value in (constants or {}).items():
        line = re.compile(r"^%s = .*$" % re.escape(constant), re.M)
        code, count = line.subn(lambda _: "%s = %r" % (constant, value), code, count=1)
        if count != 1:
            raise AssertionError("no constant %s in %s" % (constant, name))
    if edit is not None:
        edited = edit(code)
        if edited == code:
            raise AssertionError("the edit changed nothing in %s" % name)
        code = edited
    if guard is not None:
        code = guard + code
    (folder / "ingest.py").write_text(code, encoding="utf-8")
    return folder


# -- The guard ---------------------------------------------------------------

GUARD = r'''import os as _pm_guard_os, sys as _pm_guard_sys
def _pm_guard_install(log, programs, hosts):
    fd = _pm_guard_os.open(log, _pm_guard_os.O_WRONLY | _pm_guard_os.O_APPEND | _pm_guard_os.O_CREAT, 0o600)
    def note(text):
        _pm_guard_os.write(fd, (text + "\n").encode("utf-8", "replace"))
    def refuse(text):
        note("blocked " + text)
        _pm_guard_os._exit(%(exit)d)
    writes = (_pm_guard_os.O_WRONLY | _pm_guard_os.O_RDWR | _pm_guard_os.O_CREAT
              | _pm_guard_os.O_APPEND | _pm_guard_os.O_TRUNC)
    def hook(event, args):
        if event == "subprocess.Popen":
            program = args[0] if args[0] is not None else (
                args[1][0] if isinstance(args[1], (list, tuple)) else args[1])
            program = _pm_guard_os.fsdecode(program)
            if program not in programs:
                refuse("program " + program)
            note("ran " + program)
        elif event in ("os.posix_spawn", "os.exec", "os.spawn"):
            program = _pm_guard_os.fsdecode(args[0])
            if program not in programs:
                refuse("program " + program)
        elif event in ("os.system", "os.startfile", "pty.spawn", "os.forkpty"):
            refuse(event)
        elif event == "socket.getaddrinfo":
            if str(args[0]) not in hosts:
                refuse("lookup " + str(args[0]))
        elif event in ("socket.connect", "socket.sendto"):
            address = args[1]
            if not isinstance(address, tuple) or "%%s:%%s" %% address[:2] not in hosts:
                refuse("connect " + repr(address))
            note("connect %%s:%%s" %% address[:2])
        elif event == "open":
            path, mode, flags = (tuple(args) + (None, None))[:3]
            writing = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (
                isinstance(flags, int) and flags & writes)
            if writing and path not in (log, _pm_guard_os.devnull):
                refuse("write " + repr(path))
    _pm_guard_sys.addaudithook(hook)
    note("installed")
_pm_guard_install(%(log)r, %(programs)r, %(hosts)r)
del _pm_guard_install
'''


def guard(log, *, programs=(), hosts=()):
    """Code to put first in a test copy of ingest.py.

    The recipe may start only `programs` (exact paths), connect only to
    `hosts` ("127.0.0.1:PORT", and "127.0.0.1" for the lookup) and write no
    file. Anything else is logged and ends the process at once with exit 97,
    before the call happens, so pm sees `exit_status`.
    """
    return GUARD % {"exit": GUARD_EXIT, "log": str(log), "programs": tuple(programs),
                    "hosts": tuple(hosts)}


def guard_log(log):
    try:
        return Path(log).read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


# -- The script tool ---------------------------------------------------------

FAKE_SCRIPT_TOOL = r'''#!%(python)s -I
"""A fake system script tool: answers as the recipe's script would, from made-up data."""
import json, sys
args = sys.argv[1:]
with open(%(log)r, "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": args[:3] + args[4:], "script": args[3] if len(args) > 3 else None}) + "\n")
if args[:3] != ["-l", "JavaScript", "-e"] or len(args) < 4:
    sys.exit(64)
script, rest = args[3], args[4:]
with open(%(data)r, encoding="utf-8") as data:
    data = json.load(data)
mode = data.get("answer")
if mode == "exit":
    sys.exit(1)
if mode:
    print(json.dumps({"error": mode}))
    sys.exit(0)
def inside(value, start, end):
    from datetime import datetime
    def parse(text):
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parse(start) <= parse(value) < parse(end)
if 'Application("Notes")' in script:
    account, folder, start, end, limit = rest
    if (account, folder) != (data["account"], data["folder"]):
        print(json.dumps({"error": "folder_missing"}))
        sys.exit(0)
    chosen = [note for note in data["notes"] if inside(note["created"], start, end)]
    if len(chosen) > int(limit):
        print(json.dumps({"error": "too_many_notes"}))
        sys.exit(0)
    print(json.dumps({"notes": [{key: note[key] for key in ("id", "name", "created", "modified", "body")}
                                for note in chosen if not note["locked"]]}))
elif 'Application("Calendar")' in script:
    calendar, start, end, limit = rest
    if calendar != data["calendar"]:
        print(json.dumps({"error": "calendar_missing"}))
        sys.exit(0)
    chosen = [event for event in data["events"] if inside(event["end"], start, end)]
    if len(chosen) > int(limit):
        print(json.dumps({"error": "too_many_events"}))
        sys.exit(0)
    print(json.dumps({"events": [
        {key: event[key] for key in ("uid", "summary", "start", "end", "location", "description")}
        for event in chosen if not event["allday"] and not event["recurrence"]]}))
else:
    sys.exit(65)
'''


def script_tool(folder, data):
    """Write the fake tool and its data; return (program path, data path, call log)."""
    folder.mkdir(parents=True, exist_ok=True)
    program, data_path, log = folder / "osascript", folder / "data.json", folder / "calls.log"
    data_path.write_text(json.dumps(data), encoding="utf-8")
    program.write_text(FAKE_SCRIPT_TOOL % {"python": sys.executable, "log": str(log),
                                           "data": str(data_path)}, encoding="utf-8")
    program.chmod(0o700)
    return program, data_path, log


# -- The IMAP server ---------------------------------------------------------

def make_certificates(folder):
    """A test authority and a server certificate for 127.0.0.1, made with openssl.

    Returns (authority file, certificate, key), or None without openssl.
    """
    openssl = shutil.which("openssl")
    if openssl is None:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    ca_key, ca, key, request, cert = (folder / name for name in (
        "ca.key", "ca.pem", "server.key", "server.csr", "server.pem"))
    extensions = folder / "server.ext"
    extensions.write_text(
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        "extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\n"
        "subjectKeyIdentifier=hash\nauthorityKeyIdentifier=keyid,issuer\n", encoding="utf-8")
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "check": True,
             "timeout": 60, "env": {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
                                    "HOME": str(folder), "RANDFILE": str(folder / ".rnd")}}
    subprocess.run([openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt",
                    "ec_paramgen_curve:prime256v1", "-nodes", "-keyout", str(ca_key),
                    "-out", str(ca), "-days", "2", "-subj", "/CN=pm recipe test authority",
                    "-addext", "basicConstraints=critical,CA:TRUE",
                    "-addext", "keyUsage=critical,keyCertSign,cRLSign"], **quiet)
    subprocess.run([openssl, "req", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
                    "-nodes", "-keyout", str(key), "-out", str(request),
                    "-subj", "/CN=127.0.0.1"], **quiet)
    subprocess.run([openssl, "x509", "-req", "-in", str(request), "-CA", str(ca),
                    "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(cert),
                    "-days", "2", "-extfile", str(extensions)], **quiet)
    return ca, cert, key


MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def _day(text):
    day, month, year = text.split("-")
    return int(year), MONTHS.index(month.title()) + 1, int(day)


def _astring(text):
    if text.startswith('"'):
        match = re.match(r'"((?:[^"\\]|\\.)*)"', text)
        return re.sub(r"\\(.)", r"\1", match.group(1)), text[match.end():].lstrip()
    word, _, rest = text.partition(" ")
    return word, rest


class FakeImapServer:
    """IMAP4rev1 enough for imaplib, on 127.0.0.1, over TLS when given a certificate.

    `commands` records each command after its tag, the password replaced by
    <password>; `seen` lists messages whose unread mark a real server would
    have changed (a FETCH of BODY[] or RFC822 without PEEK).
    """

    def __init__(self, mailbox, *, cert=None, key=None):
        self.mailbox = mailbox
        self.commands = []
        self.seen = []
        self.context = None
        if cert is not None:
            self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            self.context.load_cert_chain(str(cert), str(key))
        self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.port = self.listener.getsockname()[1]
        self.threads = []
        self.lock = threading.Lock()
        self.accepting = threading.Thread(target=self._accept, daemon=True)
        self.accepting.start()

    def stop(self):
        try:
            self.listener.close()
        finally:
            self.accepting.join(5)
            for thread in self.threads:
                thread.join(5)

    def _accept(self):
        while True:
            try:
                conn, _ = self.listener.accept()
            except OSError:
                return
            thread = threading.Thread(target=self._serve, args=(conn,), daemon=True)
            self.threads.append(thread)
            thread.start()

    def _message(self, uid):
        for message in self.mailbox["messages"]:
            if message["uid"] == uid:
                raw = message["raw"].encode("utf-8")
                if "pad_to" in message:
                    raw += b"x" * 76 + b"\r\n"
                    raw += (b"y" * 78 + b"\r\n") * (message["pad_to"] // 80)
                return message, raw
        return None, None

    def _serve(self, conn):
        conn.settimeout(20)
        try:
            if self.context is not None:
                try:
                    conn = self.context.wrap_socket(conn, server_side=True)
                except (ssl.SSLError, OSError):
                    return
            reader = conn.makefile("rb")
            conn.sendall(b"* OK fake IMAP ready\r\n")
            selected = False
            while True:
                line = reader.readline(65536)
                if not line:
                    return
                tag, _, rest = line.decode("utf-8").rstrip("\r\n").partition(" ")
                verb, _, args = rest.partition(" ")
                verb = verb.upper()
                logged = rest
                if verb == "LOGIN":
                    user, after = _astring(args)
                    password, _ = _astring(after)
                    logged = "LOGIN %s <password>" % user
                with self.lock:
                    self.commands.append(logged)
                if verb == "CAPABILITY":
                    conn.sendall(b"* CAPABILITY IMAP4rev1 AUTH=PLAIN\r\n%s OK done\r\n"
                                 % tag.encode())
                elif verb == "LOGIN":
                    ok = (user, password) == (self.mailbox["account"], self.mailbox["password"])
                    conn.sendall(b"%s %s\r\n" % (tag.encode(), b"OK logged in" if ok
                                                 else b"NO [AUTHENTICATIONFAILED] refused"))
                elif verb == "EXAMINE":
                    name, _ = _astring(args)
                    if name != self.mailbox["folder"]:
                        conn.sendall(b"%s NO no such folder\r\n" % tag.encode())
                        continue
                    selected = True
                    conn.sendall(b"* %d EXISTS\r\n* OK [UIDVALIDITY %d] ok\r\n"
                                 b"%s OK [READ-ONLY] EXAMINE done\r\n" % (
                                     len(self.mailbox["messages"]), self.mailbox["validity"],
                                     tag.encode()))
                elif verb == "UID" and selected:
                    self._uid(conn, tag, args)
                elif verb == "LOGOUT":
                    conn.sendall(b"* BYE fake IMAP\r\n%s OK bye\r\n" % tag.encode())
                    return
                else:
                    conn.sendall(b"%s BAD not in this fake\r\n" % tag.encode())
        except (OSError, ValueError, AttributeError):
            return
        finally:
            try:
                conn.close()
            except OSError:
                pass

    def _uid(self, conn, tag, args):
        command, _, args = args.partition(" ")
        command = command.upper()
        messages = self.mailbox["messages"]
        if command == "SEARCH":
            words = args.split()
            since = before = None
            for key, value in zip(words[::2], words[1::2]):
                if key.upper() == "SINCE":
                    since = _day(value)
                elif key.upper() == "BEFORE":
                    before = _day(value)
            uids = [m["uid"] for m in messages
                    if (since is None or _day(m["internaldate"].split()[0]) >= since)
                    and (before is None or _day(m["internaldate"].split()[0]) < before)]
            conn.sendall(b"* SEARCH %s\r\n%s OK done\r\n" % (
                " ".join(map(str, uids)).encode(), tag.encode()))
            return
        if command != "FETCH":
            conn.sendall(b"%s BAD not in this fake\r\n" % tag.encode())
            return
        wanted, _, items = args.partition(" ")
        items = items.upper()
        uids = set()
        for part in wanted.split(","):
            low, _, high = part.partition(":")
            uids.update(range(int(low), int(high or low) + 1))
        out = b""
        for number, message in enumerate(messages, 1):
            if message["uid"] not in uids:
                continue
            _, raw = self._message(message["uid"])
            # "BODY.PEEK[" leaves the unread mark; "BODY[" or RFC822 would clear it.
            marks_seen = bool(re.search(r"BODY\[|RFC822(?!\.SIZE)", items))
            if marks_seen or "BODY.PEEK[" in items:
                if marks_seen:
                    self.seen.append(message["uid"])
                out += b"* %d FETCH (UID %d BODY[] {%d}\r\n%s)\r\n" % (
                    number, message["uid"], len(raw), raw)
            else:
                out += b'* %d FETCH (UID %d INTERNALDATE "%s" RFC822.SIZE %d)\r\n' % (
                    number, message["uid"], message["internaldate"].encode(), len(raw))
        conn.sendall(out + b"%s OK done\r\n" % tag.encode())


# -- A stand-in for the code listing's hard flags ----------------------------
# The listing (pm source show, source_review.py) belongs to task sources-approve
# and is not on this branch. This follows the design's lists (skill-sources.md
# section 4 step 5 and section 6, gate 3) closely enough to check the recipes.

NON_DETERMINISTIC = {"random", "secrets", "uuid", "time", "threading", "concurrent", "locale"}
NETWORK = {"subprocess", "socket", "http", "urllib", "imaplib", "smtplib"}
DYNAMIC = {"eval", "exec", "compile", "__import__"}
MAIL_CHANGES = {"STORE", "EXPUNGE", "MOVE", "COPY"}
CLOCK = {"now", "utcnow", "today"}
LISTINGS = {"listdir", "scandir", "glob", "iglob"}


def hard_flags(code, manifest):
    """(line, flag) for each hard flag in `code`."""
    tree = ast.parse(code)
    flags = []
    parents = {}
    for node in ast.walk(tree):
        for child in ast.iter_child_nodes(node):
            parents[child] = node

    def inside_sorted(node):
        while node in parents:
            node = parents[node]
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                    and node.func.id == "sorted"):
                return True
        return False

    for node in ast.walk(tree):
        line = getattr(node, "lineno", 0)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names = ([alias.name for alias in node.names] if isinstance(node, ast.Import)
                     else [node.module or ""])
            for name in names:
                top = name.split(".")[0]
                if top in NON_DETERMINISTIC:
                    flags.append((line, "imports " + top))
                if top in NETWORK and not manifest["reaches"]:
                    flags.append((line, "imports %s with no reaches" % top))
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id in DYNAMIC | {"hash", "id"}:
                flags.append((line, "calls " + func.id))
            if isinstance(func, ast.Attribute):
                if func.attr in CLOCK:
                    flags.append((line, "reads the clock (%s)" % func.attr))
                if func.attr in LISTINGS and not inside_sorted(node):
                    flags.append((line, "lists a folder unsorted (%s)" % func.attr))
                if func.attr == "getenv":
                    allowed = (node.args and isinstance(node.args[0], ast.Constant)
                               and node.args[0].value in ("HOME", "TMPDIR"))
                    if not allowed:
                        flags.append((line, "reads the environment"))
                if func.attr.upper() in MAIL_CHANGES:
                    flags.append((line, "can change mail (%s)" % func.attr))
                if func.attr == "select" and not any(
                        keyword.arg == "readonly" and isinstance(keyword.value, ast.Constant)
                        and keyword.value.value is True for keyword in node.keywords):
                    flags.append((line, "can change mail (select without readonly=True)"))
            if isinstance(func, ast.Name) and func.id in LISTINGS and not inside_sorted(node):
                flags.append((line, "lists a folder unsorted (%s)" % func.id))
        elif isinstance(node, ast.Attribute) and node.attr == "environ":
            parent = parents.get(node)
            allowed = (isinstance(parent, ast.Subscript)
                       and isinstance(getattr(parent, "slice", None), ast.Constant)
                       and parent.slice.value in ("HOME", "TMPDIR"))
            if not allowed:
                flags.append((line, "reads the environment"))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            words = set(re.findall(r"\b[A-Z]+\b", node.value))
            if words & MAIL_CHANGES:
                flags.append((line, "can change mail (%s)" % ", ".join(sorted(words & MAIL_CHANGES))))
    return sorted(set(flags))
