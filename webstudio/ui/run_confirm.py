# -*- coding: utf-8 -*-
"""The question asked before something ends flows that are still running."""

import gi

gi.require_version("Adw", "1")

from gi.repository import Adw


def ask_stop_runs(parent, count, action, on_stop, on_cancel=None):
    """Ask whether to stop ``count`` running flows.

    ``action`` is the destructive button's label ("Stop and Close").
    ``on_stop`` runs when the user agrees, ``on_cancel`` when they do not.
    """
    noun = "flow is" if count == 1 else "flows are"
    pronoun = "it" if count == 1 else "them"
    dialog = Adw.MessageDialog(
        transient_for=parent, heading="Stop Running Flows?",
        body=(f"{count} {noun} still running. Continuing now stops "
              f"{pronoun}."))
    dialog.add_response("cancel", "Keep Running")
    dialog.add_response("stop", action)
    dialog.set_response_appearance("stop", Adw.ResponseAppearance.DESTRUCTIVE)
    dialog.set_default_response("cancel")
    dialog.set_close_response("cancel")

    def answered(_dialog, response):
        if response == "stop":
            on_stop()
        elif callable(on_cancel):
            on_cancel()

    dialog.connect("response", answered)
    dialog.present()
    return dialog
