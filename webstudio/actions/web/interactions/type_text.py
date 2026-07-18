# -*- coding: utf-8 -*-
"""The Type_Text action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, LOCATOR, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Type_Text", "Browser - Page Interactions",
        "Type text into the target input or editable element, sending "
        "keystrokes in order. Existing content is kept unless it is cleared first.",
        (*LOCATOR,
         Param("text", "Text to Type", ParamType.TEXT,
               placeholder="Hello, or @variable",
               help="Literal text or an @variable holding text. Every "
                    "character is sent as a key event, so existing text stays "
                    "and new text is inserted at the caret. Use Press_Key for "
                    "ENTER, TAB, or arrow keys.")),
        catalog_summary="Type text into an element",
        notes="Waits up to the project wait timeout for the element to be "
              "clickable. It does not clear the field first, so type into an "
              "empty field or clear it beforehand. The target must be an "
              "editable input, textarea, or contenteditable element. "
              "No result is stored.",
    )

from webstudio.actions.runtime.browser import EC, wait_for

def run(ctx):
    wait_for(ctx, EC.element_to_be_clickable).send_keys(
        str(ctx.res(ctx.action.get("text"))))

ACTION = action(SPEC, run=run)
