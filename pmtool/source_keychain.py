"""IMAP app passwords in macOS Keychain, with no file or argv fallback."""

import contextlib
import ctypes as c
import sys

SERVICE = "skillpm.sources.imap"
_NOT_FOUND = -25300
_DUPLICATE = -25299
_CF_UTF8 = 0x08000100


class Unavailable(Exception):
    """A fixed, credential-free Keychain refusal."""


@contextlib.contextmanager
def _item(source_id, *, interactive=False):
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
        put(query, constant("kSecAttrAccount"), text("src-%d" % source_id))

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


def replace(source_id, password):
    """Replace with foreground consent if the login Keychain requires it."""
    with _item(source_id, interactive=True) as (write, _, _, _):
        if not write(password):
            raise Unavailable()


def remove(source_id):
    with _item(source_id) as (_, delete, _, _):
        return delete()


def present(source_id):
    """Query metadata without returning a password or prompting."""
    with _item(source_id) as (_, _, _, metadata):
        status = metadata()
        if status not in (0, _NOT_FOUND):
            raise Unavailable()
        return status == 0


def read(source_id):
    """Read in the dedicated reader context, with Keychain prompting off."""
    with _item(source_id) as (_, _, load, _):
        return load()
