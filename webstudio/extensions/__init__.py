# -*- coding: utf-8 -*-
"""Extensions: custom actions shipped in a ``.webstudio`` file.

An extension is an ordinary project file with an ``extension`` section.  Each
custom action is one of the file's subflows: the subflow's inputs become the
action's settings, and its ``Return`` becomes what the action gives back.  An
extension therefore never runs code of its own; it can only do what actions
can do, which is visible in its subflows.
"""
