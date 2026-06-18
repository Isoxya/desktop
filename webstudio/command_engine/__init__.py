# -*- coding: utf-8 -*-
"""The command language and the project changes behind it.

The engine is headless.  It reads a line with
:mod:`webstudio.command_engine.language`, checks and carries it out with
:mod:`webstudio.command_engine.engine`, and talks to a
:class:`webstudio.command_engine.target.CommandTarget` rather than a window.
"""
