"""TLS IMAP reader. A dedicated Python helper holds app passwords."""
from contextlib import contextmanager
import datetime as dt
from email import policy
from email.message import EmailMessage
from email.parser import BytesHeaderParser
import getpass
import imaplib
import io
import os
from pathlib import Path
import re
import socket
import ssl
import sys
import tempfile
import warnings

from pmtool import source_keychain as keychain
from pmtool.source_readers import (
    DeadlineSocketFile, METADATA, SourceError, UTC, WIRE, decode,
    encode, fixed_process, instant, iso, matches, order_by_time, pack,
    reader_deadline, remaining, validate_config,
)

PORT = 993
HEADER_LIMIT = 8192
LEAF_LIMIT = 48 * 1024
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
UID = re.compile(rb"[1-9][0-9]{0,9}")
TOKEN = re.compile(rb'\s*(\(|\)|"(?:[^"\\\r\n]|\\["\\])*"|[^\s()"]+)')
BODY_FIELD = r"BODY\[{}\](?:<0>)?"
BOOTSTRAP = ("import sys; sys.path.insert(0, sys.argv[1]); "
             "from pmtool.source_imap import _main; _main()")


class _TLS(imaplib.IMAP4_SSL):
    def __init__(self, host, deadline):
        self.deadline = deadline
        self.left = WIRE
        context = ssl.create_default_context()
        if not context.check_hostname or context.verify_mode != ssl.CERT_REQUIRED:
            raise SourceError()
        super().__init__(host, PORT, ssl_context=context, timeout=remaining(deadline))

    def _create_socket(self, timeout):
        plain = socket.create_connection((self.host, self.port), timeout)
        try:
            plain.settimeout(remaining(self.deadline))
            return self.ssl_context.wrap_socket(plain, server_hostname=self.host)
        except BaseException:
            plain.close()
            raise

    def open(self, host="", port=PORT, timeout=None):
        super().open(host, port, timeout)
        self.debug = 0
        self.bounded = io.BufferedReader(DeadlineSocketFile(self.sock, self.deadline))

    def _log(self, *args):
        # imaplib also caches command text at debug level zero.
        pass

    def _mesg(self, *args):
        pass

    def _command(self, *args):
        self.left = WIRE
        return super()._command(*args)

    def readline(self):
        if self.left <= 0:
            raise SourceError()
        line = self.bounded.readline(self.left)
        self.left -= len(line)
        return line

    def read(self, size):
        if not 0 <= size <= self.left:
            raise SourceError()
        raw = self.bounded.read(size)
        self.left -= len(raw)
        if len(raw) != size:
            raise SourceError()
        return raw

    def send(self, data):
        # imaplib.send also exposes the raw LOGIN command to Python audit hooks.
        self.sock.settimeout(remaining(self.deadline))
        self.sock.sendall(data)

    def shutdown(self):
        try:
            self.bounded.close()
            super().shutdown()
        finally:
            self.sock.close()


def _uid(raw):
    if not isinstance(raw, bytes) or not UID.fullmatch(raw) or int(raw) > 2**32 - 1:
        raise SourceError()
    return raw


def _quote(value):
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


@contextmanager
def _mailbox(config, password, deadline):
    try:
        imap = _TLS(config["host"], deadline)
        try:
            if imap.state != "NONAUTH" or "LOGINDISABLED" in imap.capabilities:
                raise keychain.access_error()
            # Send only LOGIN, with both strings quoted as protocol data.
            typ, _ = imap._simple_command("LOGIN", _quote(config["account"]), _quote(password))
            if typ != "OK":
                raise keychain.access_error()
            imap.state = "AUTH"
            typ, _ = imap.select(_quote(config["mailbox"]), readonly=True)
            selected = imap.untagged_responses
            values = selected.pop("UIDVALIDITY", [])
            if (typ != "OK" or "READ-ONLY" not in selected or len(values) != 1
                    or "UIDNOTSTICKY" in selected):
                raise SourceError()
            imap.validity = _uid(values[0])
            _same_scope(imap)
            yield imap
        finally:
            try:
                imap.logout()
            except (OSError, imaplib.IMAP4.error, SourceError):
                try:
                    imap.shutdown()
                except OSError:
                    pass
    except SourceError:
        raise
    except (OSError, imaplib.IMAP4.error, ValueError, OverflowError, RecursionError):
        raise SourceError() from None


def _date_key(value):
    return "%d-%s-%04d" % (value.day, MONTHS[value.month - 1], value.year)


def _internal_date(raw):
    m = re.fullmatch(rb" ?([0-9]{1,2})-([A-Za-z]{3})-([0-9]{4}) "
                     rb"([0-9]{2}):([0-9]{2}):([0-9]{2}) ([+-])([0-9]{2})([0-9]{2})", raw)
    if m is None:
        raise SourceError()
    day, month, year, hour, minute, second, sign, tz_h, tz_m = m.groups()
    if int(tz_m) >= 60:
        raise SourceError()
    offset = dt.timedelta(hours=int(tz_h), minutes=int(tz_m))
    return dt.datetime(int(year), MONTHS.index(month.decode("ascii").title()) + 1,
                       int(day), int(hour), int(minute), int(second),
                       tzinfo=dt.timezone(offset if sign == b"+" else -offset)).astimezone(UTC)


def _same_scope(imap):
    responses = imap.untagged_responses
    generation = responses.pop("UIDVALIDITY", [imap.validity])
    if (generation != [imap.validity] or
            any(key in responses for key in ("READ-WRITE", "CLOSED", "UIDNOTSTICKY"))):
        raise SourceError()


def _fetch(imap, uid, query):
    # Flush any unsolicited FETCH from before this request.
    imap.response("FETCH")
    typ, data = imap.uid("FETCH", uid, query)
    _same_scope(imap)
    if typ != "OK":
        raise SourceError()
    if data == [None]:
        # A concurrent expunge or stale UID invalidates the selection.
        raise SourceError()
    return data


def _structure(raw):
    stack, root = [], []
    target = root
    offset = 0
    while offset < len(raw):
        token = TOKEN.match(raw, offset)
        if token is None:
            raise SourceError()
        offset = token.end()
        word = token[1]
        if word == b"(":
            if len(stack) >= 32:
                raise SourceError()
            child = []
            target.append(child)
            stack.append(target)
            target = child
        elif word == b")":
            if not stack:
                raise SourceError()
            target = stack.pop()
        elif word.startswith(b'"'):
            target.append(re.sub(rb'\\(["\\])', rb'\1', word[1:-1]))
        else:
            target.append(word)
    if stack or len(root) != 1 or not isinstance(root[0], list):
        raise SourceError()
    return root[0]


def _inline(params, disposition):
    if isinstance(params, list):
        if len(params) % 2 or any(not isinstance(v, bytes) for v in params):
            raise SourceError()
        if any(key.lower().startswith((b"name", b"filename")) for key in params[::2]):
            return False
    elif params != b"NIL":
        raise SourceError()
    if disposition == b"NIL":
        return True
    if (not isinstance(disposition, list) or len(disposition) != 2
            or not isinstance(disposition[0], bytes)):
        raise SourceError()
    return (disposition[0].upper() == b"INLINE"
            and _inline(disposition[1], b"NIL"))


def _leaf(tree, prefix=""):
    if not tree:
        raise SourceError()
    if isinstance(tree[0], list):
        end = next((i for i, item in enumerate(tree) if not isinstance(item, list)), len(tree))
        if end == len(tree):
            raise SourceError()
        params, disp = (tree[end + 1:] + [b"NIL", b"NIL"])[:2]
        if _inline(params, disp):
            for i, child in enumerate(tree[:end], 1):
                leaf = _leaf(child, prefix + str(i) + ".")
                if leaf is not None:
                    return leaf
        return None
    if (len(tree) < 7 or not isinstance(tree[0], bytes) or not isinstance(tree[1], bytes)):
        raise SourceError()
    if (tree[0].upper(), tree[1].upper()) != (b"TEXT", b"PLAIN"):
        return None
    if len(tree) < 8 or not _inline(tree[2], (tree + [b"NIL"] * 2)[9]):
        return None
    encoding, size = tree[5:7]
    if not isinstance(size, bytes) or not re.fullmatch(rb"[0-9]{1,10}", size):
        raise SourceError()
    if (not isinstance(encoding, bytes) or encoding.lower() not in
            (b"7bit", b"8bit", b"base64", b"quoted-printable")):
        return None
    charset = b"us-ascii"
    if isinstance(tree[2], list):
        for key, value in zip(tree[2][::2], tree[2][1::2]):
            if key.lower() == b"charset":
                charset = value
    if not re.fullmatch(rb"[A-Za-z0-9._-]{1,64}", charset):
        return None
    return prefix.rstrip(".") or "1", int(size), encoding.decode("ascii"), charset.decode("ascii")


def _attributes(raw, attributes):
    """Read a FETCH attribute list without treating quoted data as attributes."""
    out = {}
    while raw:
        key, sep, raw = raw.partition(b" ")
        key = key.upper()
        if not sep or key not in attributes or key in out:
            raise SourceError()
        if key == b"BODYSTRUCTURE":
            # Find its outer close using the same tokenizer as the MIME parser.
            depth = 0
            end = 0
            for item in TOKEN.finditer(raw):
                if raw[end:item.start()].strip():
                    raise SourceError()
                end = item.end()
                if item[1] == b"(":
                    depth += 1
                elif item[1] == b")":
                    depth -= 1
                if depth <= 0:
                    break
            if not end or depth != 0:
                raise SourceError()
            out[key] = _structure(raw[:end])
            raw = raw[end:]
        else:
            token = TOKEN.match(raw)
            if token is None:
                raise SourceError()
            out[key] = token[1].strip(b'"')
            raw = raw[token.end():]
        if raw and not raw.startswith(b" "):
            raise SourceError()
        raw = raw.lstrip(b" ")
    if out.keys() != attributes:
        raise SourceError()
    return out


def _metadata(imap, uid):
    data = _fetch(imap, uid, "(UID INTERNALDATE RFC822.SIZE BODYSTRUCTURE)")
    if len(data) != 1 or not isinstance(data[0], bytes):
        raise SourceError()
    m = re.fullmatch(rb"[1-9][0-9]* \((.*)\)", data[0])
    if not m:
        raise SourceError()
    fields = _attributes(m[1], {b"UID", b"INTERNALDATE", b"RFC822.SIZE", b"BODYSTRUCTURE"})
    if fields[b"UID"] != uid or not re.fullmatch(rb"[0-9]{1,10}", fields[b"RFC822.SIZE"]):
        raise SourceError()
    leaf = _leaf(fields[b"BODYSTRUCTURE"])
    if leaf and leaf[1] > int(fields[b"RFC822.SIZE"]):
        raise SourceError()
    return _internal_date(fields[b"INTERNALDATE"]), leaf


def _literal(imap, uid, section, bound):
    data = _fetch(imap, uid, "(UID BODY.PEEK[%s]<0.%d>)" % (section, max(bound, 1)))
    if len(data) != 2 or not isinstance(data[0], tuple) or not isinstance(data[1], bytes):
        raise SourceError()
    prefix, literal = data[0]
    attr = BODY_FIELD.format(re.escape(section)).encode("ascii") + rb" \{([0-9]+)\}"
    m = re.fullmatch(rb"[1-9][0-9]* \((?:UID (" + UID.pattern + rb") )?" + attr,
                     prefix, re.I)
    tail = re.fullmatch(rb"(?: UID (" + UID.pattern + rb"))?\)", data[1], re.I)
    if (not m or not tail or (m[1] is None) == (tail[1] is None)
            or (m[1] or tail[1]) != uid or int(m[2]) != len(literal) or len(literal) > bound):
        raise SourceError()
    return literal


def _subject(imap, uid):
    raw = _literal(imap, uid, "HEADER.FIELDS (SUBJECT)", HEADER_LIMIT)
    if len(raw) == HEADER_LIMIT:
        return None
    headers = BytesHeaderParser(policy=policy.default).parsebytes(raw)
    return str(headers.get("Subject", ""))


def _body(imap, uid, leaf):
    section, size, encoding, charset = leaf
    raw = _literal(imap, uid, section, size)
    if len(raw) != size:
        raise SourceError()
    msg = EmailMessage(policy=policy.default)
    msg["Content-Type"] = "text/plain"
    msg["Content-Transfer-Encoding"] = encoding
    msg.set_payload(raw)
    try:
        body = msg.get_payload(decode=True).decode(charset)
    except (UnicodeError, LookupError):
        return None
    if msg.defects or any(ord(c) < 32 and c not in "\n\r\t" for c in body):
        return None
    return body


def _collect(config, password, start, end, title_filter, limit, deadline):
    records, omitted, incomplete = [], 0, False
    with _mailbox(config, password, deadline) as imap:
        since = _date_key(start - dt.timedelta(days=1))
        before = _date_key(end + dt.timedelta(days=1))
        typ, data = imap.uid("SEARCH", None, "SINCE", since, "BEFORE", before)
        _same_scope(imap)
        if typ != "OK" or len(data) != 1 or not isinstance(data[0], bytes):
            raise SourceError()
        uids = data[0].split(None, METADATA)
        if len(uids) > METADATA:
            return pack([], 1, True, limit, title_filter)
        if len(set(uids)) != len(uids):
            raise SourceError()
        candidates, by_locator = [], {}
        for raw in uids:
            uid = _uid(raw)
            at, leaf = _metadata(imap, uid)
            if not start <= at < end:
                continue
            if leaf is None:
                omitted += 1
                continue
            title = _subject(imap, uid)
            if title is None:
                incomplete = True
                omitted += 1
                continue
            if password in title:
                raise SourceError()
            matched = matches(title, title_filter)
            if leaf[1] > LEAF_LIMIT:
                omitted += 1
                incomplete |= matched
                continue
            if matched:
                locator = (imap.validity + b"/" + uid).decode("ascii")
                by_locator[locator] = (uid, leaf)
                candidates.append({"locator": locator, "title": title, "at": at})
        if incomplete and title_filter is not None:
            raise SourceError()
        for index, row in enumerate(order_by_time(candidates)):
            if len(records) == limit:
                omitted += len(candidates) - index
                break
            text = _body(imap, *by_locator[row["locator"]])
            if text is None:
                omitted += 1
                continue
            if password in text:
                raise SourceError()
            records.append(dict(row, text=text))
    return pack(records, omitted, incomplete, limit, title_filter)


def _password(value):
    if not isinstance(value, str) or not re.fullmatch(r"[ -~]{1,1024}", value):
        raise keychain.access_error()
    return value


def _execute(request, deadline):
    operation, source_id = request["operation"], request["source_id"]
    keychain.account(source_id)
    if operation == "set":
        return keychain.item("set", source_id, _password(request["password"]))
    if operation == "delete":
        return keychain.item("delete", source_id)
    config = validate_config("imap", request["config"])
    if not keychain.item("has", source_id):
        raise keychain.access_error()
    password = _password(keychain.item("get", source_id))
    if operation == "check":
        with _mailbox(config, password, deadline):
            return True
    if operation == "collect":
        return _collect(config, password, instant(request["start"]), instant(request["end"]),
                        request["title_filter"], request["limit"], deadline)
    raise SourceError()


def _main():
    try:
        request = decode(sys.stdin.buffer.read(4097))
        result = {"value": _execute(request, reader_deadline(request["deadline"]))}
    except SourceError as exc:
        result = {"state": exc.state}
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        result = {"state": "unavailable"}
    sys.stdout.buffer.write(encode(result))


def _helper(operation, source_id, deadline, **params):
    keychain.account(source_id)
    remaining(deadline)
    if sys.platform != "darwin":
        raise SourceError()
    root = str(Path(__file__).resolve().parents[1])
    env = {"HOME": os.path.expanduser("~"), "PATH": "/usr/bin:/bin"}
    request = dict(params, operation=operation, source_id=source_id, deadline=deadline)
    with tempfile.TemporaryDirectory(prefix="skillpm-source-") as cwd:
        result = fixed_process([sys.executable, "-I", "-B", "-c", BOOTSTRAP, root],
                               request, deadline, env=env, cwd=cwd)
    if not isinstance(result, dict) or set(result) != {"value"}:
        if result == {"state": "needs_access"}:
            raise keychain.access_error()
        raise SourceError()
    return result["value"]


def check(_kind, config, deadline, *, source_id=None, **_):
    if _helper("check", source_id, deadline, config=config) is not True:
        raise SourceError()
    return config


def collect(_kind, config, start, end, title_filter, limit, deadline, *, source_id=None):
    return _helper("collect", source_id, deadline, config=config, start=iso(start), end=iso(end),
                   title_filter=title_filter, limit=limit)


def set_password(source_id, *, deadline=None):
    keychain.account(source_id)
    if not sys.stdin.isatty():
        raise keychain.access_error()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            password = _password(getpass.getpass("IMAP app password: "))
    except (OSError, EOFError, getpass.GetPassWarning):
        raise keychain.access_error() from None
    if _helper("set", source_id, reader_deadline(deadline), password=password) is not True:
        raise keychain.access_error()


def remove_password(source_id, deadline):
    return _helper("delete", source_id, deadline) is True
