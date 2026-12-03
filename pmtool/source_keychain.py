"""The IMAP item in the login Keychain, called only by the reader helper."""
import ctypes as c
import os
import sys
from contextlib import ExitStack

from pmtool.source_readers import PASSWORD, SourceError, integer

SERVICE = "skillpm.sources.imap"
NOT_FOUND = -25300
DUPLICATE = -25299
UTF8 = 0x08000100
PTR = c.c_void_p
LONG = c.c_long
STATUS = c.c_int32


def account(source_id):
    if not integer(source_id, 1, 2**63 - 1):
        raise SourceError()
    return "src-%d" % source_id


def access_error():
    return SourceError(PASSWORD, state="needs_access")


class _Native:
    def __init__(self):
        if sys.platform != "darwin":
            raise SourceError()
        framework = "/System/Library/Frameworks/"
        self.cf = c.CDLL(framework + "CoreFoundation.framework/CoreFoundation")
        self.sec = c.CDLL(framework + "Security.framework/Security")

    @staticmethod
    def _function(library, name, result, *args):
        fn = getattr(library, name)
        fn.restype = result
        fn.argtypes = args
        return fn

    def _release(self, ref):
        self._function(self.cf, "CFRelease", None, PTR)(ref)

    def _owned(self, values, ref):
        if not ref:
            raise access_error()
        values.callback(self._release, ref)
        return ref

    def _constant(self, name):
        return PTR.in_dll(self.cf if name.startswith("kCF") else self.sec, name)

    def _string(self, values, text):
        fn = self._function(self.cf, "CFStringCreateWithCString", PTR, PTR, c.c_char_p, STATUS)
        return self._owned(values, fn(None, text.encode("utf-8"), UTF8))

    def _data(self, values, secret):
        data = secret.encode("ascii")
        fn = self._function(self.cf, "CFDataCreate", PTR, PTR, c.c_char_p, LONG)
        return self._owned(values, fn(None, data, len(data)))

    def _callbacks(self, name):
        return c.byref(c.c_byte.in_dll(self.cf, name))

    def _dict(self, values, **items):
        count = len(items)
        keys = (PTR * count)(*(self._constant(key).value for key in items))
        refs = (PTR * count)(*(v.value if isinstance(v, PTR) else v for v in items.values()))
        fn = self._function(self.cf, "CFDictionaryCreate", PTR, PTR, c.POINTER(PTR),
                            c.POINTER(PTR), LONG, PTR, PTR)
        return self._owned(values, fn(None, keys, refs, count,
                                       self._callbacks("kCFTypeDictionaryKeyCallBacks"),
                                       self._callbacks("kCFTypeDictionaryValueCallBacks")))

    def _login_keychain(self, values):
        disable = self._function(self.sec, "SecKeychainSetUserInteractionAllowed", STATUS, c.c_uint8)
        if disable(0) != 0:
            raise access_error()
        ref = PTR()
        open_chain = self._function(self.sec, "SecKeychainOpen", STATUS, c.c_char_p, c.POINTER(PTR))
        path = os.path.expanduser("~/Library/Keychains/login.keychain-db")
        if open_chain(os.fsencode(path), c.byref(ref)) != 0:
            raise access_error()
        self._owned(values, ref)
        flags = c.c_uint32()
        status = self._function(self.sec, "SecKeychainGetStatus", STATUS, PTR, c.POINTER(c.c_uint32))
        if status(ref, c.byref(flags)) != 0 or not flags.value & 1:
            raise access_error()
        return ref

    def _search_list(self, values, keychain):
        refs = (PTR * 1)(keychain.value)
        fn = self._function(self.cf, "CFArrayCreate", PTR, PTR, c.POINTER(PTR), LONG, PTR)
        return self._owned(values, fn(None, refs, 1, self._callbacks("kCFTypeArrayCallBacks")))

    def _read_data(self, values, ref):
        self._owned(values, ref)
        length = self._function(self.cf, "CFDataGetLength", LONG, PTR)(ref)
        if not 1 <= length <= 1024:
            raise access_error()
        pointer = self._function(self.cf, "CFDataGetBytePtr", PTR, PTR)(ref)
        return c.string_at(pointer, length).decode("ascii")

    def item(self, operation, source_id, secret=None):
        with ExitStack() as values:
            ref = self._login_keychain(values)
            base = {"kSecClass": self._constant("kSecClassGenericPassword"),
                    "kSecAttrService": self._string(values, SERVICE),
                    "kSecAttrAccount": self._string(values, account(source_id))}
            search = self._search_list(values, ref)
            query = self._dict(values, **base, kSecMatchSearchList=search)
            if operation in ("has", "get"):
                if operation == "get":
                    query = self._dict(values, **base, kSecMatchSearchList=search,
                                       kSecReturnData=self._constant("kCFBooleanTrue"))
                result = PTR()
                fn = self._function(self.sec, "SecItemCopyMatching", STATUS, PTR, c.POINTER(PTR))
                if operation == "has":
                    result_ptr = None
                else:
                    result_ptr = c.byref(result)
                status = fn(query, result_ptr)
                if status == NOT_FOUND:
                    return None
                if status != 0:
                    raise access_error()
                return True if operation == "has" else self._read_data(values, result)
            if operation == "set":
                data = self._data(values, secret)
                attrs = self._dict(values, **base, kSecUseKeychain=ref, kSecValueData=data)
                status = self._function(self.sec, "SecItemAdd", STATUS, PTR, c.POINTER(PTR))(attrs, None)
                if status == DUPLICATE:
                    update = self._dict(values, kSecValueData=data)
                    status = self._function(self.sec, "SecItemUpdate", STATUS, PTR, PTR)(query, update)
            elif operation == "delete":
                status = self._function(self.sec, "SecItemDelete", STATUS, PTR)(query)
                if status == NOT_FOUND:
                    return True
            else:
                raise SourceError()
            if status != 0:
                raise access_error()
            return True


def item(operation, source_id, secret=None):
    try:
        return _Native().item(operation, source_id, secret)
    except (AttributeError, OSError, UnicodeError, c.ArgumentError):
        raise access_error() from None
