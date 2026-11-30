"""The board's network passcode (docs/lan.md): a salted slow hash in
``<pm home>/lan-passcode.json`` (mode 0600), never the passcode itself.

scrypt (n=2^14, r=8, p=1) where the Python build has it, else PBKDF2-SHA256
with 600 000 rounds; the file says which. :func:`verify` compares derived
keys with ``hmac.compare_digest``. Nothing here logs or returns a passcode
except :func:`generate`, whose caller prints it once. Standard library
only."""

import hashlib
import hmac
import json
import os
import secrets

FILE = "lan-passcode.json"
MIN_LEN = 8
MAX_LEN = 256
SCRYPT = {"n": 1 << 14, "r": 8, "p": 1}
PBKDF2_ROUNDS = 600000
# No 0/o, 1/l/i: read off one screen, typed on a phone.
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


def path(home=None):
    if home is None:
        from pmtool import paths
        home = paths.pm_home()
    return os.path.join(home, FILE)


def _derive(secret, rec):
    salt = bytes.fromhex(rec["salt"])
    if rec["kdf"] == "scrypt":
        return hashlib.scrypt(secret, salt=salt, n=rec["n"], r=rec["r"],
                              p=rec["p"], dklen=32, maxmem=64 << 20)
    if rec["kdf"] == "pbkdf2-sha256":
        return hashlib.pbkdf2_hmac("sha256", secret, salt, rec["rounds"],
                                   dklen=32)
    raise ValueError("unknown passcode hash %r" % rec["kdf"])


def check_text(passcode):
    """Why ``passcode`` can't be used, or None."""
    if not isinstance(passcode, str) or len(passcode) < MIN_LEN:
        return "a passcode needs at least %d characters" % MIN_LEN
    if len(passcode) > MAX_LEN:
        return "a passcode has at most %d characters" % MAX_LEN
    if passcode != passcode.strip():
        return "a passcode can't start or end with a space"
    return None


def make_record(passcode, now):
    salt = secrets.token_bytes(16)
    if hasattr(hashlib, "scrypt"):
        rec = dict(SCRYPT, kdf="scrypt")
    else:  # pragma: no cover - a Python built without OpenSSL's scrypt
        rec = {"kdf": "pbkdf2-sha256", "rounds": PBKDF2_ROUNDS}
    rec.update(v=1, salt=salt.hex(), set=now)
    rec["hash"] = _derive(passcode.encode("utf-8"), rec).hex()
    return rec


def store(passcode, now, home=None):
    """Hash ``passcode`` and write the file (0600, replaced atomically).
    Returns the record (no passcode in it)."""
    why = check_text(passcode)
    if why:
        raise ValueError(why)
    rec = make_record(passcode, now)
    p = path(home)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    tmp = "%s.%s.tmp" % (p, secrets.token_hex(4))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(rec, f, sort_keys=True)
            f.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return rec


def load(home=None, p=None):
    """The stored record, or None when there is none (or it is unreadable:
    treated as no passcode, so network logins are refused)."""
    try:
        with open(p or path(home)) as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    if not (isinstance(rec, dict) and isinstance(rec.get("salt"), str)
            and isinstance(rec.get("hash"), str)
            and rec.get("kdf") in ("scrypt", "pbkdf2-sha256")):
        return None
    return rec


def record_id(rec):
    """A short id of the passcode (not of its value): sessions name the
    passcode they were made with, so a new one ends them."""
    return hashlib.sha256(("%s:%s" % (rec["salt"], rec["hash"]))
                          .encode()).hexdigest()[:16] if rec else None


def verify(passcode, rec):
    """True if ``passcode`` (str or bytes) matches ``rec``."""
    if not rec:
        return False
    if isinstance(passcode, str):
        passcode = passcode.encode("utf-8", "replace")
    if not passcode or len(passcode) > 4 * MAX_LEN:
        _derive(b"-", rec)  # the same work either way
        return False
    try:
        got = _derive(passcode, rec)
        want = bytes.fromhex(rec["hash"])
    except (ValueError, KeyError, TypeError):
        return False
    return hmac.compare_digest(got, want)


def clear(home=None):
    """Remove the stored passcode; True if there was one."""
    try:
        os.unlink(path(home))
        return True
    except FileNotFoundError:
        return False


def generate():
    """A new passcode: 16 characters in four groups (about 79 bits)."""
    chars = "".join(secrets.choice(ALPHABET) for _ in range(16))
    return "-".join(chars[i:i + 4] for i in range(0, 16, 4))
