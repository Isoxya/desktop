# -*- coding: utf-8 -*-
"""The shared running-state of the automation buttons."""

from isoxya.ui.icons import Icon


def show_run_in_progress(window):
    """Put the run controls into the state used while an automation runs."""
    window.play_btn.set_label("Stop Automation")
    window.play_btn.set_icon_name(Icon.STOP)
    window.play_btn.set_tooltip_text("Stop the running automation")
    window.play_btn.remove_css_class("suggested-action")
    window.play_btn.add_css_class("destructive-action")
    window.pause_btn.set_visible(True)
    window.pause_btn.set_sensitive(True)
    window.pause_btn.set_icon_name(Icon.PAUSE)
    window.play_again_btn.set_visible(False)
    window.set_app_interactive(False)
