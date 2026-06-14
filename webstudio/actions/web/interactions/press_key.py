# -*- coding: utf-8 -*-
"""The Press_Key action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.constants import (
    KEY_NAMES,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Press_Key", "Browser - Page Interactions",
        "Send one special key such as ENTER, TAB, or ESCAPE to the target "
        "element. Use it to submit a field, move focus, or close a menu.",
        (*LOCATOR,
         Param("key", "Key to Send", ParamType.KEY, options=KEY_NAMES,
               placeholder="ENTER",
               help="Choose ENTER, TAB, ESCAPE, an arrow key, BACKSPACE, "
                    "DELETE, HOME, END, PAGE_UP, PAGE_DOWN, SPACE, or F1-F12, "
                    "or use an @variable holding one. ESC, RETURN, and DEL are "
                    "accepted as aliases. The key is sent to the target "
                    "element, not globally.")),
        catalog_summary="Send a special key to an element",
        notes="Waits up to the project wait timeout for the element to be "
              "clickable, then sends the key to that element. ENTER often "
              "submits a form and TAB moves focus; ESCAPE usually closes a "
              "menu or dialog. This sends a special key only; use Type_Text "
              "for ordinary characters. No result is stored.",
    )

from webstudio.actions.runtime.browser import EC, resolve_key, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable).send_keys(
        resolve_key(ctx.res(ctx.action.get("key", "ENTER"))))

ACTION = action(SPEC, run=run)
