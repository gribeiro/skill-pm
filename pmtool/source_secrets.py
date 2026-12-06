"""Named source secrets in their own Keychain service or 0600 file."""
import getpass
import os
from pathlib import Path
import stat
import sys
import warnings

from pmtool import home, hosts, pm_gate, secrets_store, source_protocol
from pmtool import source_records as wire

SERVICE = "skillpm-source"
FILE_NAME = "source-secrets.json"
HUMAN_ONLY = pm_gate.SOURCE_SECRET_ONLY_TEXT
TERMINAL_ONLY = "Use a terminal to manage source secrets."


def account(name, key):
    if (not isinstance(name, str) or not source_protocol.NAME.fullmatch(name)
            or not isinstance(key, str) or not source_protocol.KEY.fullmatch(key)):
        raise ValueError("Invalid source or secret name.")
    return name + "/" + key


def _check_account(value):
    name, _, key = value.partition("/")
    return account(name, key)


def _check_secret(value):
    if not wire.utf8(value, 1, secrets_store.MAX_KEY) or wire.controls(value):
        raise ValueError("Use a nonempty secret of at most 4096 bytes without control characters.")
    return value


class _FileBackend(secrets_store.FileBackend):
    _check_name = staticmethod(_check_account)
    _check_key = staticmethod(_check_secret)

    def _check_mode(self, info):
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                or stat.S_IMODE(info.st_mode) != 0o600):
            raise secrets_store.SecretError("The source secrets file must be yours and mode 0600.")


class _KeychainBackend(secrets_store.KeychainBackend):
    _check_name = staticmethod(_check_account)
    _check_key = staticmethod(_check_secret)


def get_backend(db_path):
    if not db_path or os.fspath(db_path) == ":memory:":
        raise ValueError("Source secrets need a database file.")
    path = Path(db_path).expanduser().absolute()
    # Check the database before even considering the Keychain or an override.
    if home.is_default_db(path) and sys.platform == "darwin":
        if (os.environ.get("PM_SECRETS", "").strip().lower() != "file"
                and os.access(secrets_store.SECURITY, os.X_OK)):
            return _KeychainBackend(service=SERVICE)
    return _FileBackend(path.parent / FILE_NAME)


def status(db_path, name, keys):
    backend = get_backend(db_path)
    return {key: backend.has_key(account(name, key)) for key in keys}


class MissingSecret(ValueError):
    pass


def resolve(db_path, name, keys):
    backend = get_backend(db_path)
    result = {}
    for key in keys:
        value = backend.get_key(account(name, key))
        if value is None:
            raise MissingSecret("%s needs its secret %s; ask the user to run pm source secret %s %s."
                             % (name, key, name, key))
        result[key] = _check_secret(value)
    return result


def remove(db_path, name, keys):
    backend = get_backend(db_path)
    for key in keys:
        backend.delete_key(account(name, key))


def require_terminal():
    if hosts.role_of() != "user" or "PM_AGENT" in os.environ:
        raise ValueError(HUMAN_ONLY)
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError(TERMINAL_ONLY)


def prompt():
    require_terminal()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            return _check_secret(getpass.getpass("Source secret: "))
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        raise ValueError("Source secret was not saved.") from None


def store(db_path, name, key, value):
    get_backend(db_path).set_key(account(name, key), value)
