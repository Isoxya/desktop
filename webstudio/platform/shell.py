# -*- coding: utf-8 -*-
"""Split a command line with the host platform's own rules.

POSIX shells use :func:`shlex.split`.  Windows does not: single quotes are
literal, backslashes are path separators, and quoting follows
``CommandLineToArgvW``.  The shell action uses the same rules that a Windows
process would see when it receives the reconstructed command line.
"""

import shlex
import sys

IS_WINDOWS = sys.platform == "win32"


def _windows_argv(command):
    """Parse ``command`` exactly as Windows would for a new process."""
    text = str(command or "")
    if not text.strip():
        return []

    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32.CommandLineToArgvW.argtypes = [
        wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(wintypes.LPWSTR)
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    argc = ctypes.c_int(0)
    argv = shell32.CommandLineToArgvW(text, ctypes.byref(argc))
    if not argv:
        raise ValueError("The Windows command line could not be parsed.")
    try:
        return [argv[index] for index in range(argc.value)]
    finally:
        kernel32.LocalFree(argv)


def split_command(command):
    """Split a command line into arguments for the current platform."""
    if IS_WINDOWS:
        return _windows_argv(command)
    return shlex.split(command)
