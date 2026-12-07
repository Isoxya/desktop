# -*- coding: utf-8 -*-
"""The Press_Keys action: send keys to whatever the page has focused."""

from isoxya.actions.spec import ActionSpec, Param, ParamType
from isoxya.actions.registry import action


SPEC = ActionSpec(
    "Press_Keys", "Browser - hard actions",
    "Send keystrokes to the page's currently focused element without finding "
    "or clicking an element first.",
    (
        Param("keys", "Keys to Send", ParamType.TEXT,
              placeholder="hello@example.com, or ENTER",
              help="Literal text, or one special key name when Send As is "
                   "Special key. An @variable is accepted."),
        Param("send_as", "Send As", ParamType.SELECT,
              options=("Text", "Key name"), default="Text",
              option_labels={"Text": "Literal text",
                             "Key name": "Special key"},
              help="Literal text types every character in order. Special key "
                   "sends one named key such as ENTER, TAB, ESCAPE, "
                   "ARROW_DOWN, BACKSPACE, DELETE, HOME, END, PAGE_UP, "
                   "PAGE_DOWN, SPACE, or F1-F12."),
        Param("delay", "Delay (seconds)", ParamType.NUMBER, default=2,
              placeholder="2",
              help="Seconds to wait before sending the keys. Use 0 to send "
                   "them immediately."),
    ),
    catalog_summary="Send keys to the focused page",
    notes="Uses the browser's active element, so click or focus a field "
          "beforehand when text should be typed into it. Nothing is selected "
          "or scrolled into view by this action. Literal text is inserted at "
          "the caret and existing content is kept. No result is stored.",
)

from isoxya.actions.runtime.browser import (
    require_driver, resolve_key, wait_for_hard_action,
)


def _key_value(value, send_as):
    text = str(value)
    if not text:
        raise ValueError("Keys to Send cannot be empty.")
    if str(send_as).strip().lower().startswith("key"):
        return resolve_key(text)
    return text


def run(ctx):
    driver = require_driver(ctx.driver, ctx.name)
    keys = _key_value(
        ctx.res(ctx.action.get("keys", "")),
        ctx.res(ctx.action.get("send_as", "Text")))
    wait_for_hard_action(ctx, driver)
    driver.switch_to.active_element.send_keys(keys)


ACTION = action(SPEC, run=run)
