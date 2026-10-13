#!/usr/bin/env python3
"""Run WebStudio's unittest modules with the MSYS2 UCRT64 Python under Wine.

Examples:

    tools/windows/wine-flatpak.sh 'C:\\msys64\\ucrt64\\bin\\python.exe' \
        'Z:\\var\\home\\you\\Projects\\webstudio\\tools\\windows\\run-tests.py' \
        tests.test_platform_basics tests.test_single_instance

Set ``WEBSTUDIO_GTK_TESTS=1`` to run the opt-in GTK tests too.
"""

import os
import sys
import unittest

os.environ.setdefault(
    "PATH", r"C:\msys64\ucrt64\bin;C:\msys64\usr\bin;" + os.environ.get("PATH", ""))
os.environ.setdefault(
    "GI_TYPELIB_PATH", r"C:\msys64\ucrt64\lib\girepository-1.0")
os.environ.setdefault(
    "GSETTINGS_SCHEMA_DIR", r"C:\msys64\ucrt64\share\glib-2.0\schemas")
os.environ.setdefault(
    "XDG_DATA_DIRS", r"C:\msys64\ucrt64\share;C:\msys64\usr\share")
os.environ.setdefault("GSK_RENDERER", "cairo")

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

names = sys.argv[1:]
if names and names[0] == "--gtk":
    os.environ["WEBSTUDIO_GTK_TESTS"] = "1"
    names = names[1:]
if not names:
    print("usage: run-tests.py [--gtk] MODULE [MODULE ...]", file=sys.stderr)
    raise SystemExit(2)

loader = unittest.defaultTestLoader
suite = unittest.TestSuite(loader.loadTestsFromName(name) for name in names)
result = unittest.TextTestRunner(verbosity=2).run(suite)
raise SystemExit(0 if result.wasSuccessful() else 1)
