# -*- coding: utf-8 -*-
"""Ask about and install a bundle's embedded extras before opening it."""

from webstudio.project.bundle import bundle_extras, install_bundle_extras


def open_bundle_project(parent, filepath, on_ready, on_error=None):
    """Prompt for embedded extras, install the selected ones, then open.

    ``on_ready(choice)`` receives ``None`` when the prompt is cancelled, or a
    choice dictionary with ``profile_name`` and ``profile_token`` resolved.
    """
    subflows, profile = bundle_extras(filepath)
    if not subflows and profile is None:
        on_ready(_empty_choice())
        return None

    from webstudio.browser.ui.profile_prompt import prompt_bundle_extras

    def on_choice(choice):
        if choice is None:
            on_ready(None)
            return
        if choice["install_profile"] or choice["install_subflows"]:
            try:
                installed = install_bundle_extras(
                    filepath,
                    install_subflows=choice["install_subflows"],
                    install_profile=choice["install_profile"],
                    reuse_existing_subflows=True,
                )
            except Exception as exc:
                if callable(on_error):
                    on_error(exc)
                return
            if choice["install_profile"]:
                record = installed.get("profile") or {}
                choice["profile_name"] = (record.get("name")
                                          or (profile or {}).get("name"))
                choice["profile_token"] = (record.get("token")
                                           or (profile or {}).get("token"))
        on_ready(choice)

    return prompt_bundle_extras(parent, profile, subflows, on_choice)


def _empty_choice():
    return {
        "install_profile": False,
        "install_subflows": False,
        "profile_name": None,
        "profile_token": None,
    }
