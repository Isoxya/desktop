# -*- coding: utf-8 -*-
"""WebStudio integration for the external cef2gtk Python binding."""

import os
import sys
from pathlib import Path


def _load_binding():
    """Import the cef2gtk package from the app root or a development checkout."""
    # Optional development checkout: cef2gtk/python/cef2gtk, either as a
    # sibling project or as a submodule under this repository.  Release builds
    # fetch the binding from GitHub and stage it under app/cef2gtk.  The build
    # can force the downloaded copy with CEF2GTK_BINDINGS.
    current = Path(__file__).resolve()
    candidates = []
    configured = os.environ.get("CEF2GTK_BINDINGS")
    if configured:
        candidates.append(Path(configured).expanduser())
    candidates.extend((
        current.parents[4] / "cef2gtk" / "python",
        current.parents[3] / "cef2gtk" / "python",
    ))
    for binding_root in candidates:
        if (binding_root / "cef2gtk" / "__init__.py").is_file():
            if str(binding_root) not in sys.path:
                sys.path.insert(0, str(binding_root))
            for name in list(sys.modules):
                if name == "cef2gtk" or name.startswith("cef2gtk."):
                    del sys.modules[name]
            break
    try:
        from cef2gtk import native
    except ImportError as exc:
        raise ImportError(
            "The cef2gtk Python binding is not installed. Install it with "
            "`python -m pip install "
            "git+https://github.com/allaeddineomc/cef2gtk.git#subdirectory=python` "
            "or stage it under app/cef2gtk."
        ) from exc
    return native


native = _load_binding()
from cef2gtk import binding_available  # noqa: E402
from cef2gtk.native import (  # noqa: E402
    CefNativeError, find_runtime, runtime_available, runtime_reason,
)


__all__ = [
    "CefNativeError", "binding_available", "find_runtime", "native",
    "runtime_available", "runtime_reason",
]
