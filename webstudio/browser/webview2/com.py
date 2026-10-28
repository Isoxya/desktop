# -*- coding: utf-8 -*-
"""Small, GTK-free COM helpers for the in-house WebView2 binding.

The binding uses raw ``ctypes`` vtables instead of ``comtypes`` so the app can
ship a single loader DLL and keep the dependency surface small.  This module
only provides the pieces shared by the environment and controller bindings:
GUIDs, HRESULT checks, a pointer wrapper, and an ``IUnknown``-shaped callback
object.
"""

import ctypes
import sys


HRESULT = ctypes.c_int32
ULONG = ctypes.c_ulong
CALLBACK = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)

S_OK = 0
E_NOINTERFACE = -2147467262  # 0x80004002
E_POINTER = -2147467261      # 0x80004003
E_FAIL = -2147467259         # 0x80004005
RPC_E_CHANGED_MODE = -2147417850  # 0x80010106
COINIT_APARTMENTTHREADED = 0x2


class ComError(RuntimeError):
    """A COM call returned a failing HRESULT."""

    def __init__(self, result, message="COM call failed"):
        self.result = int(result)
        self.hresult = f"0x{self.result & 0xffffffff:08x}"
        super().__init__(f"{message} ({self.hresult})")


class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_uint32),
        ("Data2", ctypes.c_uint16),
        ("Data3", ctypes.c_uint16),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def guid(data1, data2, data3, data4):
    return GUID(
        data1, data2, data3,
        (ctypes.c_ubyte * 8)(*data4),
    )


IID_IUnknown = guid(
    0x00000000, 0x0000, 0x0000,
    (0xC0, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x46))
IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler = guid(
    0x4E8A3389, 0xC9D8, 0x4BD2,
    (0xB6, 0xB5, 0x12, 0x4F, 0xEE, 0x6C, 0xC1, 0x4D))
IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler = guid(
    0x6C4819F3, 0xC9B7, 0x4260,
    (0x81, 0x27, 0xC9, 0xF5, 0xBD, 0xE7, 0xF6, 0x8C))
IID_ICoreWebView2CallDevToolsProtocolMethodCompletedHandler = guid(
    0x5C4889F0, 0x5EF6, 0x4C5A,
    (0x95, 0x2C, 0xD8, 0xF1, 0xB9, 0x2D, 0x05, 0x74))
IID_ICoreWebView2ContentLoadingEventHandler = guid(
    0x364471E7, 0xF2BE, 0x4910,
    (0xBD, 0xBA, 0xD7, 0x20, 0x77, 0xD5, 0x1C, 0x4B))
IID_ICoreWebView2DevToolsProtocolEventReceivedEventHandler = guid(
    0xE2FDA4BE, 0x5456, 0x406C,
    (0xA2, 0x61, 0x3D, 0x45, 0x21, 0x38, 0x36, 0x2C))
IID_ICoreWebView2DevToolsProtocolEventReceiver = guid(
    0xB32CA51A, 0x8371, 0x45E9,
    (0x93, 0x17, 0xAF, 0x02, 0x1D, 0x08, 0x03, 0x67))
IID_ICoreWebView2DocumentTitleChangedEventHandler = guid(
    0xF5F2B923, 0x953E, 0x4042,
    (0x9F, 0x95, 0xF3, 0xA1, 0x18, 0xE1, 0xAF, 0xD4))
IID_ICoreWebView2NavigationCompletedEventHandler = guid(
    0xD33A35BF, 0x1C49, 0x4F98,
    (0x93, 0xAB, 0x00, 0x6E, 0x05, 0x33, 0xFE, 0x1C))
IID_ICoreWebView2SourceChangedEventHandler = guid(
    0x3C067F9F, 0x5388, 0x4772,
    (0x8B, 0x48, 0x79, 0xF7, 0xEF, 0x1A, 0xB3, 0x7C))


class EventRegistrationToken(ctypes.Structure):
    _fields_ = [("value", ctypes.c_int64)]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


def guid_equal(first, second):
    return (
        first.Data1 == second.Data1
        and first.Data2 == second.Data2
        and first.Data3 == second.Data3
        and bytes(first.Data4) == bytes(second.Data4)
    )


def check_hresult(result, message="COM call failed"):
    """Raise :class:`ComError` for a failing HRESULT, else return it."""
    result = int(result)
    if result < 0:
        raise ComError(result, message)
    return result


class ComPtr:
    """A raw COM interface pointer with vtable dispatch by slot index."""

    def __init__(self, pointer, owner=None):
        if isinstance(pointer, ctypes.c_void_p):
            self.pointer = pointer
        else:
            self.pointer = ctypes.c_void_p(pointer)
        self._owner = owner

    def invoke(self, index, restype, argtypes, args):
        if not self.pointer:
            raise ComError(E_POINTER, "COM pointer is null")
        table = ctypes.cast(
            self.pointer,
            ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)),
        ).contents
        address = table[index]
        if not address:
            raise ComError(E_POINTER, f"COM vtable slot {index} is null")
        prototype = CALLBACK(restype, ctypes.c_void_p, *argtypes)
        return prototype(address)(self.pointer, *args)

    def release(self):
        if not self.pointer:
            return 0
        try:
            return int(self.invoke(2, ULONG, [], []))
        finally:
            self.pointer = ctypes.c_void_p()


class _CallbackVtbl(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", CALLBACK(
            HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p))),
        ("AddRef", CALLBACK(ULONG, ctypes.c_void_p)),
        ("Release", CALLBACK(ULONG, ctypes.c_void_p)),
        ("Invoke", CALLBACK(
            HRESULT, ctypes.c_void_p, HRESULT, ctypes.c_void_p)),
    ]


class _CallbackObject(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_CallbackVtbl))]


class ComCallback:
    """An ``IUnknown`` + ``Invoke`` callback handed to WebView2.

    Subclasses set ``IID`` and implement :meth:`handle`.  The Python object must
    stay alive until the asynchronous COM call invokes it; callers normally keep
    it in a request/session object.
    """

    IID = IID_IUnknown

    def __init__(self):
        self._refcount = 1
        self._query_interface_fn = CALLBACK(
            HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p))(self._query_interface)
        self._add_ref_fn = CALLBACK(ULONG, ctypes.c_void_p)(self._add_ref)
        self._release_fn = CALLBACK(ULONG, ctypes.c_void_p)(self._release)
        self._invoke_fn = CALLBACK(
            HRESULT, ctypes.c_void_p, HRESULT,
            ctypes.c_void_p)(self._invoke)
        self._vtable = _CallbackVtbl(
            self._query_interface_fn,
            self._add_ref_fn,
            self._release_fn,
            self._invoke_fn,
        )
        self._object = _CallbackObject(ctypes.pointer(self._vtable))
        self.pointer = ctypes.cast(
            ctypes.pointer(self._object), ctypes.c_void_p)

    def _query_interface(self, _this, riid, ppv_object):
        if not riid or not ppv_object:
            return E_POINTER
        requested = riid.contents
        if guid_equal(requested, self.IID) \
                or guid_equal(requested, IID_IUnknown):
            self._refcount += 1
            ppv_object[0] = self.pointer
            return S_OK
        ppv_object[0] = None
        return E_NOINTERFACE

    def _add_ref(self, _this):
        self._refcount += 1
        return self._refcount

    def _release(self, _this):
        self._refcount -= 1
        return max(0, self._refcount)

    def _invoke(self, _this, result, pointer):
        try:
            self.handle(int(result), pointer)
        except Exception:
            return E_FAIL
        return S_OK

    def handle(self, result, pointer):
        raise NotImplementedError


class _EventVtbl(ctypes.Structure):
    _fields_ = [
        ("QueryInterface", CALLBACK(
            HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p))),
        ("AddRef", CALLBACK(ULONG, ctypes.c_void_p)),
        ("Release", CALLBACK(ULONG, ctypes.c_void_p)),
        ("Invoke", CALLBACK(
            HRESULT, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p)),
    ]


class _EventObject(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_EventVtbl))]


class ComEventHandler:
    """An ``IUnknown`` + two-argument ``Invoke`` event callback."""

    IID = IID_IUnknown

    def __init__(self):
        self._refcount = 1
        self._query_interface_fn = CALLBACK(
            HRESULT, ctypes.c_void_p, ctypes.POINTER(GUID),
            ctypes.POINTER(ctypes.c_void_p))(self._query_interface)
        self._add_ref_fn = CALLBACK(ULONG, ctypes.c_void_p)(self._add_ref)
        self._release_fn = CALLBACK(ULONG, ctypes.c_void_p)(self._release)
        self._invoke_fn = CALLBACK(
            HRESULT, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.c_void_p)(self._invoke)
        self._vtable = _EventVtbl(
            self._query_interface_fn,
            self._add_ref_fn,
            self._release_fn,
            self._invoke_fn,
        )
        self._object = _EventObject(ctypes.pointer(self._vtable))
        self.pointer = ctypes.cast(
            ctypes.pointer(self._object), ctypes.c_void_p)

    def _query_interface(self, _this, riid, ppv_object):
        if not riid or not ppv_object:
            return E_POINTER
        requested = riid.contents
        if guid_equal(requested, self.IID) \
                or guid_equal(requested, IID_IUnknown):
            self._refcount += 1
            ppv_object[0] = self.pointer
            return S_OK
        ppv_object[0] = None
        return E_NOINTERFACE

    def _add_ref(self, _this):
        self._refcount += 1
        return self._refcount

    def _release(self, _this):
        self._refcount -= 1
        return max(0, self._refcount)

    def _invoke(self, _this, sender, args):
        try:
            self.handle(sender, args)
        except Exception:
            return E_FAIL
        return S_OK

    def handle(self, sender, args):
        raise NotImplementedError


def co_initialize():
    """Initialize the calling thread as an STA, if possible."""
    if sys.platform != "win32":
        return RPC_E_CHANGED_MODE
    try:
        ole32 = ctypes.windll.ole32
    except AttributeError:
        return RPC_E_CHANGED_MODE
    result = int(ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED))
    if result < 0 and result != RPC_E_CHANGED_MODE:
        raise ComError(result, "CoInitializeEx")
    return result


def co_task_mem_free(value):
    """Free a string allocated by WebView2 with ``CoTaskMemFree``."""
    if not value:
        return
    try:
        ole32 = ctypes.windll.ole32
        ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
        ole32.CoTaskMemFree.restype = None
        ole32.CoTaskMemFree(ctypes.cast(value, ctypes.c_void_p))
    except Exception:
        pass


def take_string(pointer):
    """Read and free a ``LPWSTR`` returned by a COM property or callback."""
    if not pointer:
        return ""
    text = ctypes.cast(pointer, ctypes.c_wchar_p).value or ""
    co_task_mem_free(pointer)
    return text


__all__ = [
    "CALLBACK", "COINIT_APARTMENTTHREADED", "ComCallback", "ComError",
    "ComEventHandler", "ComPtr", "E_FAIL", "E_NOINTERFACE", "E_POINTER",
    "EventRegistrationToken", "GUID", "HRESULT",
    "IID_ICoreWebView2CallDevToolsProtocolMethodCompletedHandler",
    "IID_ICoreWebView2ContentLoadingEventHandler",
    "IID_ICoreWebView2CreateCoreWebView2ControllerCompletedHandler",
    "IID_ICoreWebView2CreateCoreWebView2EnvironmentCompletedHandler",
    "IID_ICoreWebView2DevToolsProtocolEventReceivedEventHandler",
    "IID_ICoreWebView2DevToolsProtocolEventReceiver",
    "IID_ICoreWebView2DocumentTitleChangedEventHandler",
    "IID_ICoreWebView2NavigationCompletedEventHandler",
    "IID_ICoreWebView2SourceChangedEventHandler", "IID_IUnknown", "RECT",
    "RPC_E_CHANGED_MODE", "S_OK", "ULONG", "check_hresult",
    "co_initialize", "co_task_mem_free", "guid", "guid_equal", "take_string",
]
