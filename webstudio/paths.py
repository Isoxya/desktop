# -*- coding: utf-8 -*-
"""Compatibility import for the application's XDG path helpers.

The implementation lives in :mod:`webstudio.app.paths`.  This top-level module
keeps imports such as ``from webstudio.paths import app_data_dir`` working for
callers that treat path locations as application-wide infrastructure.
"""

from webstudio.app.paths import *  # noqa: F401,F403
from webstudio.app.paths import __all__  # noqa: F401
