# -*- coding: utf-8 -*-
"""The shape of one action and of each setting it stores.

Action modules build their :class:`ActionSpec` from these classes and the
builders below.  Nothing here registers an action or knows about GTK.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Iterable

from webstudio.actions.constants import (
    CHIP_COLORS, CHIP_COLOR_LABELS, LOCATOR_STRATEGIES,
)

class ParamType(str, Enum):
    """What a setting holds, and therefore how it is edited.

    The value is a plain string so a spec can be serialised for the palette,
    the AI tools and (later) a plugin.
    """

    TEXT = "text"                  # one line of text, may contain @variable
    MULTILINE = "multiline"        # several lines of text
    CODE = "code"                  # Python / JavaScript / shell source
    INTEGER = "integer"            # a whole number, or @variable
    NUMBER = "number"              # a decimal number, or @variable
    BOOLEAN = "boolean"            # True / False
    SELECT = "select"              # one of a fixed list of words
    KEY = "key"                    # a key name, with suggestions
    VARIABLE = "variable"          # a variable picked from the project
    EXPRESSION = "expression"      # "name = a + b"
    CONDITION = "condition"        # "@count > 3"
    JSON = "json"                  # a JSON document typed by hand
    FIELD_LIST = "field_list"      # one "name: description" per line
    FILE_LIST = "file_list"        # a list of variable names holding files
    PATH = "path"                  # file or folder path
    DISK_PATH = "disk_path"        # a real path at an explicit disk boundary
    COORDINATES = "coordinates"    # "x, y" or "width, height"


# The settings that ask a dialog for a hand-written editor instead of one
# picked from the type.  This only changes how a setting is shown; what is
# stored stays exactly the same.
DIALOG_WIDGETS = (
    "math", "condition", "expression", "assignment", "subflow_arguments",
    "variables",
)


@dataclass(frozen=True)
class Param:
    """One setting of one action."""

    key: str
    label: str
    type: ParamType = ParamType.TEXT

    # A fixed list of words, or a callable returning one (used when the list
    # comes from the project or the provider, e.g. the AI providers).
    options: Any = None
    # Where a dialog asks for a live list when it cannot be known here, e.g.
    # "ai.models" (the models the provider reports).  The builder resolves it;
    # the palette treats such a setting as free text.
    options_from: str = ""
    required: bool = True
    default: Any = ""
    # The Python types a picked variable must hold. Empty means any type.
    accepts: tuple = ()
    # "@" when the stored value is written as "@variable"; "" when bare.
    ref_prefix: str = ""
    # A project setting that supplies the value when the action does not.
    project_default: str = ""
    placeholder: str = ""
    help: str = ""
    advanced: bool = False
    # Behind the scenes this may execute code, delete data or spend money.
    danger: bool = False

    # -- How a dialog shows the setting (never what is stored) -------------- #
    # The group the setting is placed in; "" means "Settings".
    section: str = ""
    # A named hand-written editor; "" asks for the one the type implies.
    widget: str = ""
    # A locator (XPath/CSS) value.  In these settings "@" is syntax too, so
    # only a whole-value "@variable" is a variable reference; "@id" inside
    # "//button[@id='buy']" is not.
    locator: bool = False
    # Show the setting only while these settings have one of these values:
    # ((key, (value, ...)), ...).  Presentation only.
    visible_when: tuple = ()
    # A variable-path setting may also hold ``= expression``; the expression
    # is evaluated at run time and its result is treated as the path.
    allow_expression: bool = False
    # Readable words for a fixed list of values: a dict, or a callable
    # returning one (the AI provider names come from the AI settings).
    option_labels: Any = None
    # The first choice of an optional list, for the value "use the default".
    empty_label: str = ""

    def __post_init__(self):
        # Every variable setting is a path.  Let the editor accept a dynamic
        # ``= expression`` path for all of them, not only the ones that were
        # converted first.
        if self.type is ParamType.VARIABLE:
            object.__setattr__(self, "allow_expression", True)

    @property
    def allows_variable(self) -> bool:
        """Whether "@variable" may be written in the field itself."""
        if self.type is ParamType.VARIABLE:
            # The field is itself a variable reference; its prefix says
            # whether the stored value is written with an "@".
            return self.ref_prefix == "@"
        return self.type in (
            ParamType.TEXT, ParamType.MULTILINE, ParamType.INTEGER,
            ParamType.NUMBER, ParamType.EXPRESSION, ParamType.CONDITION,
            ParamType.PATH, ParamType.DISK_PATH, ParamType.KEY,
            ParamType.COORDINATES,
        )


# Every action shares the same optional retry settings.  They are kept out of
# ActionSpec.params so old project files and the schema snapshot stay small;
# the editor, palette and command engine add them with params_with_retry.
RETRY_PARAMS = (
    Param(
        "retry_attempts", "Retry Attempts", ParamType.INTEGER,
        required=False, default=0, advanced=True, section="Retry",
        placeholder="0",
        help="Extra runs after the first failure; this is not the total "
             "number of runs. 0 disables retries. A retry happens only when "
             "the error is marked retryable and the action is safe to repeat, "
             "unless Retry Unsafe Actions is enabled.",
    ),
    Param(
        "retry_delay", "Retry Delay (seconds)", ParamType.NUMBER,
        required=False, default=1.0, advanced=True, section="Retry",
        placeholder="1",
        help="Seconds to wait before the first retry. Later retries multiply "
             "this by the backoff and are capped by Retry Max Delay.",
    ),
    Param(
        "retry_backoff", "Retry Backoff", ParamType.NUMBER,
        required=False, default=2.0, advanced=True, section="Retry",
        placeholder="2",
        help="Multiplier applied to Retry Delay after each failed attempt. "
             "2 doubles the wait each time; the minimum is 1.",
    ),
    Param(
        "retry_max_delay", "Retry Max Delay (seconds)", ParamType.NUMBER,
        required=False, default=30.0, advanced=True, section="Retry",
        placeholder="30",
        help="Upper limit in seconds for any single wait between attempts.",
    ),
    Param(
        "retry_on", "Retry On", ParamType.TEXT,
        required=False, default="", advanced=True, section="Retry",
        placeholder="http_5*, connection_error",
        help="Comma-separated error codes or glob patterns. * matches any "
             "suffix. Leave empty to retry every error marked retryable.",
    ),
    Param(
        "retry_unsafe", "Retry Unsafe Actions", ParamType.BOOLEAN,
        required=False, default=False, advanced=True, section="Retry",
        help="Set true to retry actions such as clicks or POST requests that "
             "are not known to be safe to repeat. This can duplicate a "
             "purchase, message, or record; enable it only when repetition "
             "is harmless.",
    ),
)
RETRY_KEYS = tuple(param.key for param in RETRY_PARAMS)


@dataclass(frozen=True)
class ActionSpec:
    """Everything the app knows about one action."""

    name: str
    group: str
    summary: str
    params: tuple = ()
    # The short line the editor and palette show; ``summary`` may carry the
    # longer explanation for tools.
    catalog_summary: str = ""
    # "leaf" runs and returns; "block" holds children.
    kind: str = "leaf"
    # For blocks: where it sits in the flow (if / else / loop / try / catch /
    # finally / group).  The interpreter needs this because the blocks are
    # siblings in the action list, not parents and children.
    block_role: str = ""
    danger: bool = False
    notes: str = ""
    # Whether running this action again is safe after a failure.
    idempotent: bool = False

    def param(self, key: str) -> Param | None:
        for param in self.params_with_retry:
            if param.key == key:
                return param
        return None

    @property
    def params_with_retry(self) -> tuple:
        """The action's own settings plus the shared retry settings."""
        return tuple(self.params) + RETRY_PARAMS

    @property
    def is_block(self) -> bool:
        return self.kind == "block"




# --------------------------------------------------------------------------- #
# Small builders, so each action module stays readable
# --------------------------------------------------------------------------- #
def chip_color(help_text: str) -> Param:
    return Param(
        "color", "Chip Color", ParamType.SELECT,
        options=CHIP_COLORS,
        option_labels=CHIP_COLOR_LABELS,
        required=False, default="blue",
        help=help_text or "Color used for the row label.",
    )


def locator(key: str = "locator_strategy") -> Param:
    return Param(
        key, "Element Selection Method", ParamType.SELECT,
        options=LOCATOR_STRATEGIES, default="XPath",
        project_default="default_selector",
        help="How Locator Value is interpreted. XPath uses expressions such "
             "as //button[@id='buy']; CSS Selector uses rules such as "
             "button.buy; Shadow CSS searches that rule across open shadow "
             "roots; Shadow Text matches exact visible text across open "
             "shadow roots; ID, Class Name, Name, and Tag Name match that "
             "HTML attribute; Link Text and Partial Link Text match visible "
             "link text. Closed shadow roots cannot be searched. Same-origin "
             "frames are searched after Switch_to_Frame; cross-origin frames "
             "cannot be inspected by the built-in browser. The project may "
             "supply a different default strategy.",
    )


def locator_value(key: str = "locator_value") -> Param:
    return Param(
        key, "Locator Value", ParamType.TEXT,
        locator=True,
        placeholder="//button[@id='buy']  |  .price  |  @selector",
        help="The selector text for Element Selection Method, or an explicit "
             "@variable that holds it. Do not prefix XPath with xpath= or CSS "
             "with css=; the method already says which kind it is. Choose a "
             "locator that matches exactly one element. Use Test to check a "
             "literal value against the page already open in the Browser "
             "panel; testing does not start or navigate the browser and uses "
             "the current frame when a run session has one.",
    )


def save_to(label: str = "Save into variable name", accepts: tuple = (),
            default: str = "", section: str = "") -> Param:
    if default:
        help_text = (
            f"Name of the variable that receives the result, without @. "
            f"Leave empty to use the default name '{default}'. An existing "
            "variable with that name is replaced.")
    else:
        help_text = (
            "Optional variable name that receives the result, without @. "
            "Leave empty to discard the result.")
    return Param(
        "save_to", label, ParamType.VARIABLE,
        required=False, accepts=accepts, default=default,
        help=help_text,
        section=section, allow_expression=True,
    )


def element_params(extra: Iterable[Param] = ()) -> tuple:
    return (locator(), locator_value(), *tuple(extra))


LOCATOR = element_params()
