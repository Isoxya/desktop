# -*- coding: utf-8 -*-
"""Native Windows notification-area icon and balloon notifications.

GTK's ``Gio.Notification`` has no Windows backend, so the tray icon is built
from the Win32 APIs directly.  It lives on its own message-loop thread and
marshals Open/Quit clicks back to the GTK main loop.  The same icon carries
the background-mode balloon notices.
"""

import ctypes
import sys
import threading
import uuid
from pathlib import Path

from ctypes import wintypes


WM_APP = 0x8000
WM_NULL = 0x0000
WM_COMMAND = 0x0111
WM_CLOSE = 0x0010
WM_DESTROY = 0x0002
WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_QUIT = 0x0012

NIN_SELECT = 0x0400
NIN_BALLOONUSERCLICK = 0x0405
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004
NIF_INFO = 0x00000010
NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIIF_INFO = 0x00000001
NIIF_WARNING = 0x00000002
IDI_APPLICATION = 32512
IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040
MF_STRING = 0x00000000
MF_SEPARATOR = 0x00000800
TPM_RIGHTBUTTON = 0x0002
TPM_BOTTOMALIGN = 0x0020
ID_OPEN = 1001
ID_QUIT = 1002
ID_ACTION_BASE = 2000
ERROR_CLASS_ALREADY_EXISTS = 1410

_WINFUNCTYPE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)
WNDPROC = _WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
    wintypes.WPARAM, wintypes.LPARAM)


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", ctypes.c_ubyte * 8),
    ]


class _NotifyIconUnion(ctypes.Union):
    _fields_ = [
        ("uTimeout", wintypes.UINT),
        ("uVersion", wintypes.UINT),
    ]


class NOTIFYICONDATAW(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", wintypes.HICON),
        ("szTip", wintypes.WCHAR * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", wintypes.WCHAR * 256),
        ("u", _NotifyIconUnion),
        ("szInfoTitle", wintypes.WCHAR * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", _GUID),
        ("hBalloonIcon", wintypes.HICON),
    ]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HANDLE),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class _Win32:
    """The small Win32 surface the tray icon uses."""

    def __init__(self):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.shell32 = ctypes.WinDLL("shell32", use_last_error=True)

        self.user32.RegisterClassW.argtypes = (ctypes.POINTER(WNDCLASSW),)
        self.user32.RegisterClassW.restype = wintypes.ATOM
        self.user32.CreateWindowExW.argtypes = (
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
            wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wintypes.HWND, wintypes.HMENU,
            wintypes.HINSTANCE, wintypes.LPVOID)
        self.user32.CreateWindowExW.restype = wintypes.HWND
        self.user32.DestroyWindow.argtypes = (wintypes.HWND,)
        self.user32.DestroyWindow.restype = wintypes.BOOL
        self.user32.DefWindowProcW.argtypes = (
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.user32.DefWindowProcW.restype = ctypes.c_ssize_t
        self.user32.GetMessageW.argtypes = (
            ctypes.POINTER(wintypes.MSG), wintypes.HWND,
            wintypes.UINT, wintypes.UINT)
        self.user32.GetMessageW.restype = wintypes.BOOL
        self.user32.TranslateMessage.argtypes = (
            ctypes.POINTER(wintypes.MSG),)
        self.user32.TranslateMessage.restype = wintypes.BOOL
        self.user32.DispatchMessageW.argtypes = (
            ctypes.POINTER(wintypes.MSG),)
        self.user32.DispatchMessageW.restype = ctypes.c_ssize_t
        self.user32.PostQuitMessage.argtypes = (ctypes.c_int,)
        self.user32.PostQuitMessage.restype = None
        self.user32.PostMessageW.argtypes = (
            wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.user32.PostMessageW.restype = wintypes.BOOL
        self.user32.PostThreadMessageW.argtypes = (
            wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        self.user32.PostThreadMessageW.restype = wintypes.BOOL
        self.user32.RegisterWindowMessageW.argtypes = (wintypes.LPCWSTR,)
        self.user32.RegisterWindowMessageW.restype = wintypes.UINT
        self.user32.GetCursorPos.argtypes = (ctypes.POINTER(wintypes.POINT),)
        self.user32.GetCursorPos.restype = wintypes.BOOL
        self.user32.SetForegroundWindow.argtypes = (wintypes.HWND,)
        self.user32.SetForegroundWindow.restype = wintypes.BOOL
        self.user32.CreatePopupMenu.argtypes = ()
        self.user32.CreatePopupMenu.restype = wintypes.HMENU
        self.user32.AppendMenuW.argtypes = (
            wintypes.HMENU, wintypes.UINT, ctypes.c_size_t,
            wintypes.LPCWSTR)
        self.user32.AppendMenuW.restype = wintypes.BOOL
        self.user32.TrackPopupMenu.argtypes = (
            wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int,
            ctypes.c_int, wintypes.HWND, wintypes.LPVOID)
        self.user32.TrackPopupMenu.restype = wintypes.BOOL
        self.user32.DestroyMenu.argtypes = (wintypes.HMENU,)
        self.user32.DestroyMenu.restype = wintypes.BOOL
        self.user32.LoadIconW.argtypes = (
            wintypes.HINSTANCE, ctypes.c_void_p)
        self.user32.LoadIconW.restype = wintypes.HICON
        self.user32.LoadImageW.argtypes = (
            wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
            ctypes.c_int, ctypes.c_int, wintypes.UINT)
        self.user32.LoadImageW.restype = wintypes.HANDLE

        self.kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        self.kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
        self.kernel32.GetCurrentThreadId.argtypes = ()
        self.kernel32.GetCurrentThreadId.restype = wintypes.DWORD

        self.shell32.Shell_NotifyIconW.argtypes = (
            wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATAW))
        self.shell32.Shell_NotifyIconW.restype = wintypes.BOOL

    def last_error(self):
        return ctypes.get_last_error()


class WindowsTray:
    """A Windows notification-area icon with balloon notifications."""

    def __init__(self, on_open=None, on_quit=None, dispatch=None):
        self._on_open = on_open
        self._on_quit = on_quit
        self._dispatch_callback = dispatch
        self._api = None
        self._thread = None
        self._thread_id = 0
        self._hwnd = None
        self._icon = None
        self._nid = None
        self._icon_shown = False
        self._started = False
        self._closed = False
        self._stop = False
        self._ready = threading.Event()
        self._last_key = None
        self._actions = []
        self._menu_actions = []
        self._taskbar_created = 0
        self._wndproc_ref = None
        self._class_name = "WebStudioTray-" + uuid.uuid4().hex

    def start(self):
        """Create the hidden window and tray icon, or return ``False``."""
        if self._closed:
            return False
        if self._started and self._thread is not None \
                and self._thread.is_alive():
            return True
        if self._thread is not None and self._thread.is_alive():
            return self._ready.wait(2.0) and self._started
        self._stop = False
        self._ready.clear()
        self._thread = threading.Thread(
            target=self._run, name="WebStudio-tray", daemon=True)
        self._thread.start()
        return self._ready.wait(2.0) and self._started

    def show(self):
        """Make the tray icon visible."""
        if not self.start():
            return False
        if self._icon_shown:
            return True
        nid = self._nid
        if nid is None:
            return False
        # A previous notification leaves NIF_INFO in the shared structure.
        # Restore the icon's own flags before adding it back.
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_APP + 1
        nid.hIcon = self._icon
        nid.szTip = "WebStudio"
        try:
            self._icon_shown = bool(
                self._api.shell32.Shell_NotifyIconW(
                    NIM_ADD, ctypes.byref(nid)))
        except Exception as exc:
            print(f"Could not show the WebStudio tray icon: {exc}")
            self._icon_shown = False
        return self._icon_shown

    def hide(self):
        """Remove the tray icon and any visible balloon."""
        if not self._icon_shown or self._api is None or self._nid is None:
            self._last_key = None
            self._actions = []
            return False
        try:
            self._api.shell32.Shell_NotifyIconW(
                NIM_DELETE, ctypes.byref(self._nid))
        except Exception as exc:
            print(f"Could not hide the WebStudio tray icon: {exc}")
        self._icon_shown = False
        self._last_key = None
        self._actions = []
        return True

    def notify(self, key, title, body, urgent=False, actions=()):
        """Show a balloon/toast notification through the tray icon.

        ``actions`` are ``(label, callback)`` pairs added to the icon's
        right-click menu for as long as this notice is current.
        """
        if not self.show():
            return False
        nid = self._nid
        if nid is None:
            return False
        self._actions = list(actions)
        nid.uFlags = NIF_INFO
        nid.szInfo = str(body or "")[:255]
        nid.szInfoTitle = str(title or "")[:63]
        nid.dwInfoFlags = NIIF_WARNING if urgent else NIIF_INFO
        nid.uTimeout = 10000
        try:
            ok = bool(self._api.shell32.Shell_NotifyIconW(
                NIM_MODIFY, ctypes.byref(nid)))
            if not ok:
                # Explorer restarts lose the icon while our flag still says it
                # is visible.  Re-add it once, then retry the balloon.
                self._icon_shown = False
                if self.show():
                    nid.uFlags = NIF_INFO
                    nid.szInfo = str(body or "")[:255]
                    nid.szInfoTitle = str(title or "")[:63]
                    nid.dwInfoFlags = (
                        NIIF_WARNING if urgent else NIIF_INFO)
                    nid.uTimeout = 10000
                    ok = bool(self._api.shell32.Shell_NotifyIconW(
                        NIM_MODIFY, ctypes.byref(nid)))
        except Exception as exc:
            print(f"Could not show the WebStudio notification: {exc}")
            return False
        if ok:
            self._last_key = key
        return ok

    def withdraw(self, key=None):
        """Dismiss the current balloon when it belongs to ``key``."""
        if self._api is None or self._nid is None:
            return False
        if key is not None and self._last_key != key:
            return False
        nid = self._nid
        nid.uFlags = NIF_INFO
        nid.szInfo = ""
        nid.szInfoTitle = ""
        nid.dwInfoFlags = 0
        nid.uTimeout = 0
        try:
            self._api.shell32.Shell_NotifyIconW(
                NIM_MODIFY, ctypes.byref(nid))
        except Exception:
            return False
        self._last_key = None
        self._actions = []
        return True

    def stop(self):
        """Remove the icon and end the tray message loop."""
        self._closed = True
        self._stop = True
        if self._hwnd and self._api is not None:
            try:
                self._api.user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive():
            thread.join(1.0)
        self._thread = None
        self._started = False

    # -- tray thread ------------------------------------------------------- #
    def _run(self):
        try:
            self._api = _Win32()
            self._thread_id = self._api.kernel32.GetCurrentThreadId()
            self._create_window()
            self._add_icon()
            self._started = True
        except Exception as exc:
            print(f"Could not start the WebStudio tray icon: {exc}")
            self._started = False
            self._ready.set()
            self._cleanup()
            return
        self._ready.set()
        try:
            self._message_loop()
        finally:
            self._cleanup()
            self._started = False

    def _create_window(self):
        api = self._api
        self._wndproc_ref = WNDPROC(self._window_proc)
        wc = WNDCLASSW()
        wc.style = 0
        wc.lpfnWndProc = self._wndproc_ref
        wc.cbClsExtra = 0
        wc.cbWndExtra = 0
        wc.hInstance = api.kernel32.GetModuleHandleW(None)
        wc.hIcon = self._load_icon()
        wc.hCursor = None
        wc.hbrBackground = None
        wc.lpszMenuName = None
        wc.lpszClassName = self._class_name
        if not api.user32.RegisterClassW(ctypes.byref(wc)):
            if api.last_error() != ERROR_CLASS_ALREADY_EXISTS:
                raise OSError(api.last_error(), "RegisterClassW failed")
        self._hwnd = api.user32.CreateWindowExW(
            0, self._class_name, "WebStudio", 0, 0, 0, 0, 0,
            None, None, wc.hInstance, None)
        if not self._hwnd:
            raise OSError(api.last_error(), "CreateWindowExW failed")
        self._taskbar_created = api.user32.RegisterWindowMessageW(
            "TaskbarCreated")
        self._icon = wc.hIcon

    def _load_icon(self):
        api = self._api
        for path in _icon_candidates():
            try:
                icon = api.user32.LoadImageW(
                    None, str(path), IMAGE_ICON, 0, 0,
                    LR_LOADFROMFILE | LR_DEFAULTSIZE)
            except Exception:
                icon = None
            if icon:
                return icon
        return api.user32.LoadIconW(
            None, ctypes.c_void_p(IDI_APPLICATION))

    def _add_icon(self):
        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = self._hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_APP + 1
        nid.hIcon = self._icon
        nid.szTip = "WebStudio"
        if not self._api.shell32.Shell_NotifyIconW(
                NIM_ADD, ctypes.byref(nid)):
            raise OSError(self._api.last_error(), "Shell_NotifyIconW failed")
        self._nid = nid
        self._icon_shown = True

    def _message_loop(self):
        msg = wintypes.MSG()
        while not self._stop:
            result = self._api.user32.GetMessageW(
                ctypes.byref(msg), None, 0, 0)
            if result in (0, -1):
                break
            self._api.user32.TranslateMessage(ctypes.byref(msg))
            self._api.user32.DispatchMessageW(ctypes.byref(msg))

    def _cleanup(self):
        if self._icon_shown and self._api is not None and self._nid is not None:
            try:
                self._api.shell32.Shell_NotifyIconW(
                    NIM_DELETE, ctypes.byref(self._nid))
            except Exception:
                pass
            self._icon_shown = False
        if self._hwnd and self._api is not None:
            try:
                self._api.user32.DestroyWindow(self._hwnd)
            except Exception:
                pass
        self._hwnd = None
        self._nid = None

    def _window_proc(self, hwnd, message, wparam, lparam):
        if message == WM_APP + 1:
            event = int(lparam) & 0xFFFF
            if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK,
                         NIN_SELECT, NIN_BALLOONUSERCLICK):
                self._dispatch(self._on_open)
            elif event == WM_RBUTTONUP:
                self._show_menu()
            return 0
        if self._taskbar_created and message == self._taskbar_created:
            # Explorer restarted and removed every notification icon.  Add
            # ours again before the next notice needs it.
            self._icon_shown = False
            self.show()
            return 0
        if message == WM_COMMAND:
            ident = int(wparam) & 0xFFFF
            if ident == ID_OPEN:
                self._dispatch(self._on_open)
            elif ident == ID_QUIT:
                self._dispatch(self._on_quit)
            elif ID_ACTION_BASE <= ident:
                index = ident - ID_ACTION_BASE
                if index < len(self._menu_actions):
                    self._dispatch(self._menu_actions[index][1])
            return 0
        if message == WM_CLOSE:
            self._api.user32.DestroyWindow(hwnd)
            return 0
        if message == WM_DESTROY:
            self._api.user32.PostQuitMessage(0)
            return 0
        return self._api.user32.DefWindowProcW(
            hwnd, message, wparam, lparam)

    def _show_menu(self):
        api = self._api
        point = wintypes.POINT()
        api.user32.GetCursorPos(ctypes.byref(point))
        menu = api.user32.CreatePopupMenu()
        if not menu:
            self._menu_actions = []
            return
        self._menu_actions = list(self._actions)
        try:
            api.user32.AppendMenuW(menu, MF_STRING, ID_OPEN, "Open WebStudio")
            for index, (label, _callback) in enumerate(self._menu_actions):
                api.user32.AppendMenuW(
                    menu, MF_STRING, ID_ACTION_BASE + index, str(label))
            api.user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            api.user32.AppendMenuW(menu, MF_STRING, ID_QUIT, "Quit WebStudio")
            api.user32.SetForegroundWindow(self._hwnd)
            api.user32.TrackPopupMenu(
                menu, TPM_RIGHTBUTTON | TPM_BOTTOMALIGN,
                point.x, point.y, 0, self._hwnd, None)
            api.user32.PostMessageW(self._hwnd, WM_NULL, 0, 0)
        finally:
            # Keep the list until the next menu: Windows may deliver
            # WM_COMMAND just after TrackPopupMenu returns.
            api.user32.DestroyMenu(menu)

    def _dispatch(self, callback):
        if callback is None:
            return
        if self._dispatch_callback is not None:
            self._dispatch_callback(callback)
        else:
            callback()


def _icon_candidates():
    """Likely locations of the committed Windows icon."""
    candidates = []
    try:
        candidates.append(Path(sys.argv[0]).resolve().parent / "webstudio.ico")
    except Exception:
        pass
    try:
        candidates.append(Path(sys.executable).resolve().parents[3]
                          / "webstudio.ico")
    except Exception:
        pass
    try:
        candidates.append(Path(__file__).resolve().parents[2]
                          / "packaging" / "windows" / "webstudio.ico")
    except Exception:
        pass
    return candidates
