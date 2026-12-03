"""IMAP app passwords in macOS Keychain, with no file or argv fallback."""

import contextlib
import ctypes as c
import hashlib
import os
import sys

from pmtool import home, images, install_guard, serve_lifeline

SERVICE = "skillpm.sources.imap"
DISABLE_ENV = "PM_SOURCE_KEYCHAIN_DISABLED"
_NOT_FOUND = -25300
_DUPLICATE = -25299
_CF_UTF8 = 0x08000100


class Unavailable(Exception):
    """A fixed, credential-free Keychain refusal."""


def backend(conn):
    """Return the Keychain backend only for the installed app's home database."""
    if DISABLE_ENV in os.environ or serve_lifeline.OWNER_ENV in os.environ:
        raise Unavailable()
    # The login Keychain follows the OS account, even when HOME is redirected.
    if os.path.realpath(home.user_home()) != os.path.realpath(home.user_home({})):
        raise Unavailable()
    path = images.db_file(conn)
    if not path or not home.is_default_db(path):
        raise Unavailable()
    app = home.app_link()
    if not app or not install_guard.runs_installed_app(app) or not images.home_matches(conn):
        raise Unavailable()
    return _Keychain(conn, hashlib.sha256(os.fsencode(path)).hexdigest())


@contextlib.contextmanager
def _item(account, *, interactive=False):
    if sys.platform != "darwin":
        raise Unavailable()
    security = c.CDLL("/System/Library/Frameworks/Security.framework/Security")
    core = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    ref = c.c_void_p

    def bind(library, name, result, *args):
        fn = getattr(library, name)
        fn.restype = result
        fn.argtypes = args
        return fn

    create_dict = bind(core, "CFDictionaryCreateMutable", ref, ref, c.c_long, ref, ref)
    string = bind(core, "CFStringCreateWithCString", ref, ref, c.c_char_p, c.c_uint)
    data = bind(core, "CFDataCreate", ref, ref, c.c_char_p, c.c_long)
    put = bind(core, "CFDictionarySetValue", None, ref, ref, ref)
    release = bind(core, "CFRelease", None, ref)
    add = bind(security, "SecItemAdd", c.c_int, ref, ref)
    update = bind(security, "SecItemUpdate", c.c_int, ref, ref)
    remove = bind(security, "SecItemDelete", c.c_int, ref)
    copy = bind(security, "SecItemCopyMatching", c.c_int, ref, c.POINTER(ref))
    length = bind(core, "CFDataGetLength", c.c_long, ref)
    pointer = bind(core, "CFDataGetBytePtr", ref, ref)
    if not interactive:
        disable = bind(security, "SecKeychainSetUserInteractionAllowed", c.c_int, c.c_ubyte)
        if disable(False):
            raise Unavailable()

    with contextlib.ExitStack() as cleanup:
        def own(value):
            if not value:
                raise Unavailable()
            cleanup.callback(release, value)
            return value

        def constant(name):
            return ref.in_dll(security, name)

        def dictionary():
            return own(create_dict(None, 0, None, None))

        def text(value):
            return own(string(None, value.encode("utf-8"), _CF_UTF8))

        query = dictionary()
        put(query, constant("kSecClass"), constant("kSecClassGenericPassword"))
        put(query, constant("kSecAttrService"), text(SERVICE))
        put(query, constant("kSecAttrAccount"), text(account))

        def replace(value):
            raw = value.encode("utf-8")
            secret = own(data(None, raw, len(raw)))
            attributes = dictionary()
            put(attributes, constant("kSecValueData"), secret)
            status = update(query, attributes)
            if status == _NOT_FOUND:
                put(query, constant("kSecValueData"), secret)
                status = add(query, None)
                if status == _DUPLICATE:
                    raise Unavailable()
            return status == 0

        def read():
            put(query, constant("kSecReturnData"), ref.in_dll(core, "kCFBooleanTrue"))
            value = ref()
            status = copy(query, c.byref(value))
            if status == _NOT_FOUND:
                return None
            if status:
                raise Unavailable()
            owned = own(value)
            return c.string_at(pointer(owned), length(owned)).decode("utf-8")

        yield replace, lambda: remove(query) in (0, _NOT_FOUND), read, lambda: copy(query, None)


class _Keychain:
    def __init__(self, conn, namespace):
        self._conn = conn
        self._namespace = namespace

    def _account(self, source_id):
        row = self._conn.execute(
            "SELECT credential_id FROM skill_sources WHERE id = ? AND kind = 'imap'",
            (source_id,)).fetchone()
        if row is None:
            raise Unavailable()
        return "src-%s-%s" % (self._namespace, row[0])

    def replace(self, source_id, password):
        """Replace with foreground consent if the login Keychain requires it."""
        with _item(self._account(source_id), interactive=True) as (write, _, _, _):
            if not write(password):
                raise Unavailable()

    def remove(self, source_id):
        with _item(self._account(source_id)) as (_, delete, _, _):
            return delete()

    def present(self, source_id):
        """Query metadata without returning a password or prompting."""
        with _item(self._account(source_id)) as (_, _, _, metadata):
            status = metadata()
            if status not in (0, _NOT_FOUND):
                raise Unavailable()
            return status == 0

    def read(self, source_id):
        """Read in the dedicated reader context, with Keychain prompting off."""
        with _item(self._account(source_id)) as (_, _, load, _):
            return load()
