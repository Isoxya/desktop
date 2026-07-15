# -*- coding: utf-8 -*-
"""Reading projects written by older releases.

Renaming an action, moving an old parameter spelling to its current key, and
giving blocks the children list they did not used to need all happen here.
"""

def _ensure_block_children(actions):
    """Give every block action a children list.

    This is the migration path for projects saved before an action became a
    block -- notably Action_Group, which used to be Comment_Note -- and for
    old action names and parameter spellings such as
    Save_Dictionary_as_JSON's ``dictionary`` key.
    """
    from webstudio.actions.constants import ACTION_NAME_ALIASES
    from webstudio.actions.registry import get_spec, normalize_action
    from webstudio.actions.runtime.python_safety import needs_trusted
    from webstudio.actions.runtime.shell_safety import looks_like_shell

    def walk(items):
        for action in items:
            raw_name = str(action.get("name") or "")
            if raw_name in ACTION_NAME_ALIASES:
                # Rename the action and move any old parameter spellings to
                # their current keys, so the editor sees the same fields the
                # executor reads.
                normalized = normalize_action(action)
                action.clear()
                action.update(normalized)
                name = str(action.get("name") or "")
            else:
                name = raw_name
            if name == "Run_Python_Code" and "trusted" not in action \
                    and needs_trusted(action.get("code", "")):
                # Older projects used driver directly in Python.  Trusted
                # mode is the explicit, visible compatibility path.
                action["trusted"] = True
            if name == "Run_Shell_Command_Script" \
                    and "shell" not in action \
                    and looks_like_shell(action.get("command", "")):
                # The old action always used a shell.  Keep projects with
                # pipes or builtins working while new actions use argv.
                action["shell"] = True
            spec = get_spec(name)
            if spec is not None and spec.is_block \
                    and not isinstance(action.get("children"), list):
                action["children"] = []
            children = action.get("children")
            if isinstance(children, list):
                walk(children)

    walk(actions)
