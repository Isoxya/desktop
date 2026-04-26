# -*- coding: utf-8 -*-
"""The actions that can be put in a workflow, and everything they take.

This module is the single source of truth for the action surface.  It holds,
for every action:

* which group it belongs to and what it does,
* whether it is a leaf or a block,
* every parameter it stores -- with the type it holds, whether it is
  required, its default, the values it accepts, and how a dialog should
  present it,
* the legacy spellings of a value, so old projects keep loading.

The command palette, the action editor, the dialog builder and (later) the AI
tools all read from here, so they cannot drift apart again.

The names hold neither spaces nor slashes, so that an action can be named in a
command line without any quoting.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Callable, Iterable

from webstudio.utils.helpers import split_var_path, walk_path

# --------------------------------------------------------------------------- #
# What can be put in a workflow
# --------------------------------------------------------------------------- #
ACTION_CATALOG = {
### catalog
    "Variables & Data Handling": [
        ("Set_Variable", "Define or modify a workflow variable"),
        ("Delete_Variable", "Delete an existing workflow variable"),
        ("Get_List_Item_by_Index", "Retrieve an item from a list by index into a variable"),
        ("Update_List_Item_by_Index", "Update a specific list index with a new value"),
        ("Get_Folder_Item_by_Index", "Retrieve a file or folder from a directory by index with custom sorting"),
        ("Get_Dictionary_Item", "Retrieve a value from a dictionary by key into a variable"),
        ("Update_Dictionary_Item", "Update or add a key-value pair in a dictionary"),
        ("Save_Dictionary_as_JSON", "Export dictionary or list variable to a JSON file on disk"),
    ],
    "Scripting & Automation": [
        ("Run_Python_Code", "Execute custom inline Python code with access to workflow variables"),
        ("Run_Shell_Command_Script", "Execute local shell command or script and capture output"),
        ("API_Call", "Send HTTP/REST request and save response into a variable"),
        ("RegEx_Match_Extract", "Test string against regular expression pattern and extract matches"),
        ("Math_Operation", "Add, subtract, or multiply numbers and strings"),
        ("User_Prompt_Ask_for_User_Input", "Pause execution and prompt user for input value"),
        ("Comment_Note", "Add a non-executable documentation note"),
    ],
    "AI": [
        ("Prompt_AI", "Send a prompt to an AI provider and save the answer in a variable"),
        ("Extract_Fields_with_AI", "Read a page and pull the fields you name into a dictionary"),
    ],
    "Logic & Control Flow": [
        ("Wait", "Pause workflow execution for a duration"),
        ("If_Condition", "Conditional branch evaluation block"),
        ("Else_Block", "Fallback branch block"),
        ("Repeat_Loop", "Repeat nested actions a fixed number of times"),
        ("While_Loop", "Repeat nested actions while condition is true"),
        ("Try_Catch", "Try-catch block for error handling and recovery"),
        ("Catch_Block", "Fallback error handler block"),
        ("Finally_Block", "Always executed final block"),
        ("Break", "Break out of current loop or exit block"),
    ],
    "Browser - Navigation & Sessions": [
        ("Open_URL", "Navigate browser to target website URL"),
        ("Go_Back", "Navigate back in browser history"),
        ("Go_Forward", "Navigate forward in browser history"),
        ("Refresh_Page", "Reload current webpage"),
        ("Open_New_Tab", "Open and switch focus to a new blank browser tab"),
        ("Open_New_Window", "Open and switch focus to a new browser window"),
        ("Switch_Tab", "Switch focus to target window tab index"),
        ("Close_Tab", "Close current active browser tab"),
        ("Close_Browser", "Close entire browser session and quit"),
        ("Switch_to_Frame", "Target embedded iframe context"),
        ("Switch_to_Parent_Frame", "Return focus from iframe to parent context"),
        ("Maximize_Window", "Expand browser window to maximum screen size"),
        ("Minimize_Window", "Minimize browser window"),
        ("Fullscreen_Window", "Put browser window into full screen mode"),
        ("Set_Window_Size", "Resize browser window dimensions (Width, Height)"),
        ("Add_Cookie", "Inject session/auth cookie into browser store"),
        ("Delete_Cookie", "Remove specific named cookie"),
        ("Delete_All_Cookies", "Clear browser session cookies entirely"),
        ("Take_Screenshot", "Capture visual page snapshot to disk"),
    ],
    "Browser - Page Interactions": [
        ("Type_Text", "Send keyboard input into input field"),
        ("Press_Key", "Send special keyboard keys (Enter, Tab, Esc)"),
        ("Press_Element", "Click element matching selector"),
        ("Double_Click_Element", "Perform double-click action"),
        ("Right_Click_Element", "Open context menu on element"),
        ("Hover_Over_Element", "Simulate mouse hover"),
        ("Drag_and_Drop_Element", "Drag source element onto target element"),
        ("Select_Dropdown_Option", "Pick dropdown choice"),
        ("Check_Box", "Check a checkbox or select a radio element (skipped if already selected)"),
        ("Upload_File", "Send local file path to file input"),
        ("Scroll_to_Element", "Smoothly scroll element into view"),
        ("Scroll_by_Pixels", "Scroll viewport by X, Y pixel offsets"),
    ],
    "Browser - Data Extraction & Waits": [
        ("Get_Element_Text", "Extract element text into variable"),
        ("Get_Element_Attribute", "Extract HTML attribute into variable"),
        ("Save_Element_to_Disk", "Download element source URL/image into downloads folder"),
        ("Get_Page_Title", "Capture current page title metadata"),
        ("Get_Current_URL", "Capture active browser URL address"),
        ("Extract_Table_Data", "Scrape tabular data structures"),
        ("Wait_for_Page_to_Load", "Wait until DOM document ready state is complete"),
        ("Wait_for_URL_to_Contain", "Pause until URL includes expected text"),
        ("Wait_for_Page_Title", "Pause until page title includes expected text"),
        ("Wait_for_Element_Visible", "Pause until element appears in DOM"),
        ("Wait_for_Element_Clickable", "Pause until element is interactive/clickable"),
        ("Wait_for_Element_Invisible", "Pause until element vanishes from viewport"),
        ("Wait_for_Element_Stale", "Wait until element is detached from DOM"),
        ("Execute_JavaScript", "Run raw JS code snippet"),
        ("Accept_Alert", "Accept browser JavaScript popup alert"),
        ("Dismiss_Alert", "Dismiss browser JavaScript popup alert"),
        ("Assert_Element_Exists", "Validate element presence condition"),
    ],
}


# --------------------------------------------------------------------------- #
# The shape of a setting
# --------------------------------------------------------------------------- #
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
    PATH = "path"                  # a file or folder path
    COORDINATES = "coordinates"    # "x, y" or "width, height"


# The settings that ask a dialog for a hand-written editor instead of one
# picked from the type.  This only changes how a setting is shown; what is
# stored stays exactly the same.
DIALOG_WIDGETS = ("math", "condition")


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
    # The name used by an older release, migrated on load.
    aliases: tuple = ()
    # Turns a legacy value into the current spelling.
    upgrade: Callable[[Any], Any] | None = None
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
    # Show the setting only while these settings have one of these values:
    # ((key, (value, ...)), ...).  Presentation only.
    visible_when: tuple = ()
    # Readable words for a fixed list of values: a dict, or a callable
    # returning one (the AI provider names come from the AI settings).
    option_labels: Any = None
    # The first choice of an optional list, for the value "use the default".
    empty_label: str = ""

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
            ParamType.PATH, ParamType.KEY, ParamType.COORDINATES,
        )


@dataclass(frozen=True)
class ActionSpec:
    """Everything the app knows about one action."""

    name: str
    group: str
    summary: str
    params: tuple = ()
    # "leaf" runs and returns; "block" holds children.
    kind: str = "leaf"
    # For blocks: where it sits in the flow (if / else / loop / try / catch /
    # finally).  The interpreter needs this because the blocks are siblings in
    # the action list, not parents and children.
    block_role: str = ""
    danger: bool = False
    notes: str = ""

    def param(self, key: str) -> Param | None:
        for param in self.params:
            if param.key == key:
                return param
        return None

    @property
    def is_block(self) -> bool:
        return self.kind == "block"


# --------------------------------------------------------------------------- #
# Words shared by several actions
# --------------------------------------------------------------------------- #
LOCATOR_STRATEGIES = (
    "XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name",
    "Link Text", "Partial Link Text",
)

DRAG_LOCATOR_STRATEGIES = (
    "XPath", "CSS Selector", "ID", "Class Name", "Name", "Tag Name",
)

HTTP_METHODS = ("GET", "POST", "PUT", "DELETE", "PATCH", "HEAD", "OPTIONS")

KEY_NAMES = (
    "ENTER", "TAB", "ESCAPE", "ARROW_UP", "ARROW_DOWN", "ARROW_LEFT",
    "ARROW_RIGHT", "BACKSPACE", "DELETE", "HOME", "END", "PAGE_UP",
    "PAGE_DOWN", "SPACE",
    "F1", "F2", "F3", "F4", "F5", "F6", "F7", "F8", "F9", "F10", "F11", "F12",
)

FOLDER_SORT_FIELDS = ("Name", "Size", "Modification Time")
FOLDER_SORT_ORDERS = ("Ascending (Not Reversed)", "Descending (Reversed)")

EXTRACT_SOURCES = ("page", "html", "shot", "variable")

DOWNLOAD_ATTRIBUTES = ("src", "href", "data-src", "data-href")

ATTRIBUTE_SUGGESTIONS = (
    "href", "src", "id", "class", "name", "value", "type", "alt", "title",
    "data-*", "style",
)


# Legacy spellings, migrated when an old project is read.
def _upgrade_sort_field(value: Any) -> Any:
    words = {
        "name": "Name",
        "size": "Size",
        "modified": "Modification Time",
        "modification time": "Modification Time",
    }
    text = str(value or "").strip()
    return words.get(text.lower(), text)


def _upgrade_sort_order(value: Any) -> Any:
    words = {
        "ascending": "Ascending (Not Reversed)",
        "asc": "Ascending (Not Reversed)",
        "not reversed": "Ascending (Not Reversed)",
        "ascending (not reversed)": "Ascending (Not Reversed)",
        "descending": "Descending (Reversed)",
        "desc": "Descending (Reversed)",
        "reversed": "Descending (Reversed)",
        "descending (reversed)": "Descending (Reversed)",
    }
    text = str(value or "").strip()
    return words.get(text.lower(), text)


def ai_provider_options() -> list:
    """The providers the AI settings know, read lazily to avoid a cycle."""
    try:
        from webstudio.ai import PROVIDERS
    except Exception:
        return []
    return list(PROVIDERS.keys())


def ai_provider_labels() -> dict:
    """The readable names of the AI providers, read lazily."""
    try:
        from webstudio.ai import PROVIDERS
    except Exception:
        return {}
    return {key: str(info.get("label") or key)
            for key, info in PROVIDERS.items()}


# --------------------------------------------------------------------------- #
# Small builders, so the table below stays readable
# --------------------------------------------------------------------------- #
def _locator(key: str = "locator_strategy") -> Param:
    return Param(
        key, "Element Selection Method", ParamType.SELECT,
        options=LOCATOR_STRATEGIES, default="XPath",
        project_default="default_selector",
        help="How the element is found.",
    )


def _locator_value(key: str = "locator_value") -> Param:
    return Param(
        key, "Locator Value", ParamType.TEXT,
        placeholder=".price, //button[@id='buy']",
        help="The selector itself, or @variable.",
    )


def _save_to(label: str = "Save into variable name", accepts: tuple = (),
             default: str = "", section: str = "") -> Param:
    return Param(
        "save_to", label, ParamType.VARIABLE,
        required=False, accepts=accepts, default=default,
        help="Leave empty to use the default name shown.",
        section=section,
    )


def _element_params(extra: Iterable[Param] = ()) -> tuple:
    return (_locator(), _locator_value(), *tuple(extra))


LOCATOR = _element_params()


# --------------------------------------------------------------------------- #
# Every action, with every setting
# --------------------------------------------------------------------------- #
ACTION_SPECS = (
    # -- Variables & Data Handling ------------------------------------------ #
    ActionSpec(
        "Set_Variable", "Variables & Data Handling",
        "Define or modify a workflow variable",
        (
            Param(
                "assignment", "Assignment", ParamType.EXPRESSION,
                placeholder="status = active",
                help="variable = value. The value may be text, a number, "
                     "true/false, @another_variable, or a sum of them.",
            ),
        ),
    ),
    ActionSpec(
        "Delete_Variable", "Variables & Data Handling",
        "Delete an existing workflow variable",
        (
            Param("variable", "Variable Name to Delete", ParamType.VARIABLE,
                  ref_prefix="@"),
        ),
    ),
    ActionSpec(
        "Get_List_Item_by_Index", "Variables & Data Handling",
        "Retrieve an item from a list by index into a variable",
        (
            Param("list", "List Variable", ParamType.VARIABLE, accepts=(list,),
                  ref_prefix="@"),
            Param("index", "Index", ParamType.INTEGER, default="0",
                  placeholder="0",
                  help="Negative indexes count from the end."),
            _save_to("Save item into variable name", default="list_item"),
        ),
    ),
    ActionSpec(
        "Update_List_Item_by_Index", "Variables & Data Handling",
        "Update a specific list index with a new value",
        (
            Param("list", "List Variable", ParamType.VARIABLE, accepts=(list,),
                  ref_prefix="@"),
            Param("index", "Index", ParamType.INTEGER, default="0"),
            Param("value", "New Value", ParamType.EXPRESSION,
                  accepts=(str, int, float, bool, dict, list),
                  help="A value, @variable, or a quoted string."),
        ),
    ),
    ActionSpec(
        "Get_Folder_Item_by_Index", "Variables & Data Handling",
        "Retrieve a file or folder from a directory by index with custom sorting",
        (
            Param("folder", "Folder Variable", ParamType.VARIABLE,
                  accepts=(str,), ref_prefix="@"),
            Param("sort_by", "Sort by", ParamType.SELECT,
                  options=FOLDER_SORT_FIELDS, default="Name",
                  aliases=("sort",),
                  upgrade=_upgrade_sort_field),
            Param("sort_order", "Sort order", ParamType.SELECT,
                  options=FOLDER_SORT_ORDERS,
                  default="Ascending (Not Reversed)",
                  aliases=("order",),
                  upgrade=_upgrade_sort_order),
            Param("index", "Index", ParamType.INTEGER, default="0"),
            _save_to("Save item into variable name", default="folder_item"),
        ),
    ),
    ActionSpec(
        "Get_Dictionary_Item", "Variables & Data Handling",
        "Retrieve a value from a dictionary by key into a variable",
        (
            Param("dictionary", "Dictionary Variable", ParamType.VARIABLE,
                  accepts=(dict,), ref_prefix="@", aliases=("dict",)),
            Param("key", "Key", ParamType.TEXT),
            _save_to("Save value into variable name", default="dict_val"),
        ),
    ),
    ActionSpec(
        "Update_Dictionary_Item", "Variables & Data Handling",
        "Update or add a key-value pair in a dictionary",
        (
            Param("dictionary", "Dictionary Variable", ParamType.VARIABLE,
                  accepts=(dict,), ref_prefix="@", aliases=("dict",)),
            Param("key", "Key", ParamType.TEXT),
            Param("value", "New Value", ParamType.EXPRESSION,
                  accepts=(str, int, float, bool, dict, list)),
        ),
    ),
    ActionSpec(
        "Save_Dictionary_as_JSON", "Variables & Data Handling",
        "Export dictionary or list variable to a JSON file on disk",
        (
            Param("dictionary", "Dictionary Variable", ParamType.VARIABLE,
                  accepts=(dict, list), ref_prefix="@", aliases=("dict",)),
            Param("path", "Destination File Path", ParamType.PATH,
                  default="data.json", placeholder="data.json"),
        ),
    ),

    # -- Scripting & Automation --------------------------------------------- #
    ActionSpec(
        "Run_Python_Code", "Scripting & Automation",
        "Execute custom inline Python code with access to workflow variables",
        (
            Param("code", "Python Code", ParamType.CODE,
                  placeholder="variables['total'] = 1 + 2",
                  help="Read and write workflow variables through the "
                       "`variables` dictionary. Full Python builtins are "
                       "available.",
                  danger=True),
        ),
        danger=True,
        notes="Runs arbitrary code in the app's process.",
    ),
    ActionSpec(
        "Run_Shell_Command_Script", "Scripting & Automation",
        "Execute local shell command or script and capture output",
        (
            Param("command", "Shell Command / Script", ParamType.CODE,
                  placeholder="python3 script.py", danger=True),
            _save_to("Save output into variable name", accepts=(str,),
                     default="shell_output"),
        ),
        danger=True,
        notes="Goes through the user's shell; there is no timeout today.",
    ),
    ActionSpec(
        "API_Call", "Scripting & Automation",
        "Send HTTP/REST request and save response into a variable",
        (
            Param("method", "HTTP Method", ParamType.SELECT,
                  options=HTTP_METHODS, default="GET"),
            Param("url", "Request URL", ParamType.TEXT,
                  placeholder="https://api.example.com/items"),
            Param("headers", "Headers", ParamType.MULTILINE, required=False,
                  placeholder="Content-Type: application/json",
                  help="One Key: Value per line, or a JSON object."),
            Param("body", "Request Body", ParamType.MULTILINE, required=False,
                  help="JSON, form data, or @variable. Ignored for GET."),
            _save_to("Save response into variable name",
                     accepts=(str, dict, list), default="api_response"),
        ),
    ),
    ActionSpec(
        "RegEx_Match_Extract", "Scripting & Automation",
        "Test string against regular expression pattern and extract matches",
        (
            Param("pattern", "Regular Expression Pattern", ParamType.TEXT),
            Param("text", "Input Text", ParamType.TEXT,
                  placeholder="The text to search, or @variable"),
            Param("group", "Capture Group Index", ParamType.INTEGER,
                  required=False, default="0",
                  help="0 is the whole match; 1 is the first group."),
            _save_to("Save match into variable name", accepts=(str,),
                     default="regex_match"),
        ),
    ),
    ActionSpec(
        "Math_Operation", "Scripting & Automation",
        "Add, subtract, or multiply numbers and strings",
        (
            Param("assignment", "Assignment", ParamType.EXPRESSION,
                  placeholder="total = @price + 5",
                  help="target = first + second. Only +, - and * are "
                       "supported, with spaces around the operator.",
                  widget="math"),
        ),
    ),
    ActionSpec(
        "User_Prompt_Ask_for_User_Input", "Scripting & Automation",
        "Pause execution and prompt user for input value",
        (
            Param("question", "Prompt Title / Question", ParamType.TEXT,
                  default="Input Required", required=False),
            _save_to("Save answer into variable name", accepts=(str,),
                     default="user_input"),
        ),
    ),
    ActionSpec(
        "Comment_Note", "Scripting & Automation",
        "Add a non-executable documentation note",
        (
            Param("note", "Note / Documentation Text", ParamType.MULTILINE,
                  required=False, default=""),
        ),
    ),

    # -- AI ------------------------------------------------------------------ #
    ActionSpec(
        "Prompt_AI", "AI",
        "Send a prompt to an AI provider and save the answer in a variable",
        (
            Param("prompt", "Prompt", ParamType.MULTILINE,
                  placeholder="Summarise @page_text in three lines.",
                  help="Write @variable to insert a variable's value.",
                  section="Prompt"),
            Param("provider", "Provider", ParamType.SELECT,
                  options=ai_provider_options, options_from="ai.providers",
                  option_labels=ai_provider_labels,
                  required=False, help="Empty uses AI Settings.",
                  section="AI", empty_label="Use AI Settings"),
            Param("model", "Model", ParamType.SELECT,
                  options_from="ai.models", required=False,
                  placeholder="Leave empty to use AI Settings",
                  section="AI", empty_label="Use AI Settings"),
            Param("files", "Attachments", ParamType.FILE_LIST,
                  required=False, default=[], section="Attachments"),
            _save_to("Save answer into variable name", accepts=(str,),
                     default="ai_response", section="Output"),
        ),
    ),
    ActionSpec(
        "Extract_Fields_with_AI", "AI",
        "Read a page and pull the fields you name into a dictionary",
        (
            Param("source", "Read from", ParamType.SELECT,
                  options=EXTRACT_SOURCES, default="page",
                  option_labels={
                      "page": "Current page (visible text)",
                      "html": "Current page (HTML)",
                      "shot": "Screenshot of the page",
                      "variable": "A variable",
                  },
                  help="Visible text, page HTML, a screenshot, or a variable.",
                  section="Content"),
            Param("content", "Content Variable", ParamType.VARIABLE,
                  accepts=(str,), required=False,
                  help="Required when Read from is 'variable'.",
                  section="Content",
                  visible_when=(("source", ("variable",)),)),
            Param("fields", "Fields", ParamType.FIELD_LIST,
                  placeholder="title: the product title\nprice: the price",
                  help="One field per line; a colon adds a description.",
                  section="Fields"),
            Param("provider", "Provider", ParamType.SELECT,
                  options=ai_provider_options, options_from="ai.providers",
                  option_labels=ai_provider_labels,
                  required=False, help="Empty uses AI Settings.",
                  section="AI", empty_label="Use AI Settings"),
            Param("model", "Model", ParamType.SELECT,
                  options_from="ai.models", required=False,
                  placeholder="Leave empty to use AI Settings",
                  section="AI", empty_label="Use AI Settings"),
            Param("files", "Attachments", ParamType.FILE_LIST,
                  required=False, default=[], section="Attachments"),
            _save_to("Save fields into variable name", accepts=(dict,),
                     default="ai_fields", section="Output"),
        ),
    ),

    # -- Logic & Control Flow ------------------------------------------------ #
    ActionSpec(
        "Wait", "Logic & Control Flow",
        "Pause workflow execution for a duration",
        (
            Param("seconds", "Duration (seconds)", ParamType.NUMBER,
                  default="1"),
        ),
    ),
    ActionSpec(
        "If_Condition", "Logic & Control Flow",
        "Conditional branch evaluation block",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@count > 3",
                  help="left operator right, where operator is "
                       "==, !=, >, <, >= or <=.",
                  widget="condition"),
        ),
        kind="block", block_role="if",
        notes="Holds the actions run when the condition is true.",
    ),
    ActionSpec(
        "Else_Block", "Logic & Control Flow",
        "Fallback branch block",
        (), kind="block", block_role="else",
        notes="Holds the actions run when the preceding If was false.",
    ),
    ActionSpec(
        "Repeat_Loop", "Logic & Control Flow",
        "Repeat nested actions a fixed number of times",
        (
            Param("count", "Number of Repetitions", ParamType.INTEGER,
                  default="1"),
        ),
        kind="block", block_role="loop",
    ),
    ActionSpec(
        "While_Loop", "Logic & Control Flow",
        "Repeat nested actions while condition is true",
        (
            Param("condition", "Condition", ParamType.CONDITION,
                  placeholder="@count < 10",
                  widget="condition"),
        ),
        kind="block", block_role="loop",
    ),
    ActionSpec(
        "Try_Catch", "Logic & Control Flow",
        "Try-catch block for error handling and recovery",
        (
            _save_to("Save error message into variable name", accepts=(str,),
                     default="error_message"),
        ),
        kind="block", block_role="try",
        notes="The old unused 'condition' setting was removed from the schema.",
    ),
    ActionSpec(
        "Catch_Block", "Logic & Control Flow",
        "Fallback error handler block",
        (), kind="block", block_role="catch",
    ),
    ActionSpec(
        "Finally_Block", "Logic & Control Flow",
        "Always executed final block",
        (), kind="block", block_role="finally",
    ),
    ActionSpec(
        "Break", "Logic & Control Flow",
        "Break out of current loop or exit block",
        (),
    ),

    # -- Browser - Navigation & Sessions ------------------------------------- #
    ActionSpec(
        "Open_URL", "Browser - Navigation & Sessions",
        "Navigate browser to target website URL",
        (
            Param("url", "Target URL", ParamType.TEXT,
                  placeholder="https://example.com"),
        ),
    ),
    ActionSpec("Go_Back", "Browser - Navigation & Sessions",
               "Navigate back in browser history", ()),
    ActionSpec("Go_Forward", "Browser - Navigation & Sessions",
               "Navigate forward in browser history", ()),
    ActionSpec("Refresh_Page", "Browser - Navigation & Sessions",
               "Reload current webpage", ()),
    ActionSpec("Open_New_Tab", "Browser - Navigation & Sessions",
               "Open and switch focus to a new blank browser tab", ()),
    ActionSpec("Open_New_Window", "Browser - Navigation & Sessions",
               "Open and switch focus to a new browser window", (),
               notes="The built-in browser opens a tab for this today."),
    ActionSpec(
        "Switch_Tab", "Browser - Navigation & Sessions",
        "Switch focus to target window tab index",
        (
            Param("index", "Target Tab Index", ParamType.INTEGER,
                  default="0"),
        ),
    ),
    ActionSpec("Close_Tab", "Browser - Navigation & Sessions",
               "Close current active browser tab", (),
               notes="Closing the last tab currently opens DuckDuckGo."),
    ActionSpec("Close_Browser", "Browser - Navigation & Sessions",
               "Close entire browser session and quit", ()),
    ActionSpec(
        "Switch_to_Frame", "Browser - Navigation & Sessions",
        "Target embedded iframe context",
        (
            Param("frame", "Frame Name / ID / Index", ParamType.TEXT,
                  placeholder="0, checkout-frame, or @variable"),
        ),
    ),
    ActionSpec("Switch_to_Parent_Frame", "Browser - Navigation & Sessions",
               "Return focus from iframe to parent context", ()),
    ActionSpec("Maximize_Window", "Browser - Navigation & Sessions",
               "Expand browser window to maximum screen size", ()),
    ActionSpec("Minimize_Window", "Browser - Navigation & Sessions",
               "Minimize browser window", ()),
    ActionSpec("Fullscreen_Window", "Browser - Navigation & Sessions",
               "Put browser window into full screen mode", ()),
    ActionSpec(
        "Set_Window_Size", "Browser - Navigation & Sessions",
        "Resize browser window dimensions (Width, Height)",
        (
            Param("size", "Window Width, Height", ParamType.COORDINATES,
                  placeholder="1280, 800"),
        ),
    ),
    ActionSpec(
        "Add_Cookie", "Browser - Navigation & Sessions",
        "Inject session/auth cookie into browser store",
        (
            Param("cookie", "Cookie Name=Value", ParamType.TEXT,
                  placeholder="session=abc123"),
        ),
    ),
    ActionSpec(
        "Delete_Cookie", "Browser - Navigation & Sessions",
        "Remove specific named cookie",
        (
            Param("cookie", "Cookie Name", ParamType.TEXT),
        ),
    ),
    ActionSpec("Delete_All_Cookies", "Browser - Navigation & Sessions",
               "Clear browser session cookies entirely", ()),
    ActionSpec(
        "Take_Screenshot", "Browser - Navigation & Sessions",
        "Capture visual page snapshot to disk",
        (
            Param("path", "Destination File Path", ParamType.PATH,
                  required=False, default="screenshot.png",
                  help="A folder gets a timestamped file name."),
        ),
    ),

    # -- Browser - Page Interactions ----------------------------------------- #
    ActionSpec(
        "Type_Text", "Browser - Page Interactions",
        "Send keyboard input into input field",
        (*LOCATOR,
         Param("text", "Text to type", ParamType.TEXT,
               placeholder="Hello, or @variable")),
    ),
    ActionSpec(
        "Press_Key", "Browser - Page Interactions",
        "Send special keyboard keys (Enter, Tab, Esc)",
        (*LOCATOR,
         Param("key", "Special Key", ParamType.KEY, options=KEY_NAMES,
               placeholder="ENTER")),
    ),
    ActionSpec("Press_Element", "Browser - Page Interactions",
               "Click element matching selector", LOCATOR),
    ActionSpec("Double_Click_Element", "Browser - Page Interactions",
               "Perform double-click action", LOCATOR),
    ActionSpec("Right_Click_Element", "Browser - Page Interactions",
               "Open context menu on element", LOCATOR),
    ActionSpec("Hover_Over_Element", "Browser - Page Interactions",
               "Simulate mouse hover", LOCATOR),
    ActionSpec(
        "Drag_and_Drop_Element", "Browser - Page Interactions",
        "Drag source element onto target element",
        (
            Param("source_strategy", "Source Selection Method", ParamType.SELECT,
                  options=DRAG_LOCATOR_STRATEGIES, default="XPath",
                  project_default="default_selector"),
            Param("source_value", "Source Locator Value", ParamType.TEXT),
            Param("target_strategy", "Target Selection Method", ParamType.SELECT,
                  options=DRAG_LOCATOR_STRATEGIES, default="XPath",
                  project_default="default_selector"),
            Param("target_value", "Target Locator Value", ParamType.TEXT),
        ),
    ),
    ActionSpec(
        "Select_Dropdown_Option", "Browser - Page Interactions",
        "Pick dropdown choice",
        (*LOCATOR,
         Param("option", "Option text/value", ParamType.TEXT)),
    ),
    ActionSpec("Check_Box", "Browser - Page Interactions",
               "Check a checkbox or select a radio element (skipped if already selected)",
               LOCATOR,
               notes="A <select> is handled through Select_Dropdown_Option."),
    ActionSpec(
        "Upload_File", "Browser - Page Interactions",
        "Send local file path to file input",
        (*LOCATOR,
         Param("file", "File Variable", ParamType.VARIABLE, accepts=(str,),
               ref_prefix="@")),
    ),
    ActionSpec("Scroll_to_Element", "Browser - Page Interactions",
               "Smoothly scroll element into view", LOCATOR),
    ActionSpec(
        "Scroll_by_Pixels", "Browser - Page Interactions",
        "Scroll viewport by X, Y pixel offsets",
        (
            Param("offset", "Scroll Amount X, Y", ParamType.COORDINATES,
                  placeholder="0, 500"),
        ),
    ),

    # -- Browser - Data Extraction & Waits ----------------------------------- #
    ActionSpec(
        "Get_Element_Text", "Browser - Data Extraction & Waits",
        "Extract element text into variable",
        (*LOCATOR, _save_to("Save into variable name", accepts=(str,),
                            default="scraped_text")),
    ),
    ActionSpec(
        "Get_Element_Attribute", "Browser - Data Extraction & Waits",
        "Extract HTML attribute into variable",
        (*LOCATOR,
         Param("attribute", "Attribute name", ParamType.TEXT,
               default="href", options=ATTRIBUTE_SUGGESTIONS),
         _save_to("Save into variable name", accepts=(str,),
                  default="scraped_attr")),
    ),
    ActionSpec(
        "Save_Element_to_Disk", "Browser - Data Extraction & Waits",
        "Download element source URL/image into downloads folder",
        (*LOCATOR,
         Param("attribute", "Source Attribute", ParamType.SELECT,
               options=DOWNLOAD_ATTRIBUTES, default="src"),
         Param("folder", "Destination", ParamType.VARIABLE, accepts=(str,),
               ref_prefix="@",
               help="A file path or a folder to download into.")),
        notes="The executor currently ignores this path (reads res('folder')).",
    ),
    ActionSpec(
        "Get_Page_Title", "Browser - Data Extraction & Waits",
        "Capture current page title metadata",
        (_save_to("Save into variable name", accepts=(str,),
                  default="page_title"),),
    ),
    ActionSpec(
        "Get_Current_URL", "Browser - Data Extraction & Waits",
        "Capture active browser URL address",
        (_save_to("Save into variable name", accepts=(str,),
                  default="current_url"),),
    ),
    ActionSpec(
        "Extract_Table_Data", "Browser - Data Extraction & Waits",
        "Scrape tabular data structures",
        (*LOCATOR, _save_to("Save table rows into variable name",
                            accepts=(list,), default="table_data")),
    ),
    ActionSpec(
        "Wait_for_Page_to_Load", "Browser - Data Extraction & Waits",
        "Wait until DOM document ready state is complete",
        (
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default="10",
                  help="Empty uses the project's wait timeout."),
        ),
    ),
    ActionSpec(
        "Wait_for_URL_to_Contain", "Browser - Data Extraction & Waits",
        "Pause until URL includes expected text",
        (
            Param("url_part", "Expected URL substring", ParamType.TEXT),
        ),
    ),
    ActionSpec(
        "Wait_for_Page_Title", "Browser - Data Extraction & Waits",
        "Pause until page title includes expected text",
        (
            Param("title", "Expected Page Title", ParamType.TEXT),
        ),
    ),
    ActionSpec("Wait_for_Element_Visible", "Browser - Data Extraction & Waits",
               "Pause until element appears in DOM", LOCATOR),
    ActionSpec("Wait_for_Element_Clickable", "Browser - Data Extraction & Waits",
               "Pause until element is interactive/clickable", LOCATOR),
    ActionSpec("Wait_for_Element_Invisible", "Browser - Data Extraction & Waits",
               "Pause until element vanishes from viewport", LOCATOR),
    ActionSpec("Wait_for_Element_Stale", "Browser - Data Extraction & Waits",
               "Wait until element is detached from DOM", LOCATOR),
    ActionSpec(
        "Execute_JavaScript", "Browser - Data Extraction & Waits",
        "Run raw JS code snippet",
        (
            Param("code", "JavaScript Code", ParamType.CODE,
                  placeholder="return document.title;"),
        ),
        notes="The result is logged, not stored in a variable.",
    ),
    ActionSpec("Accept_Alert", "Browser - Data Extraction & Waits",
               "Accept browser JavaScript popup alert", ()),
    ActionSpec("Dismiss_Alert", "Browser - Data Extraction & Waits",
               "Dismiss browser JavaScript popup alert", ()),
    ActionSpec("Assert_Element_Exists", "Browser - Data Extraction & Waits",
               "Validate element presence condition", LOCATOR),
)


# --------------------------------------------------------------------------- #
# Derived tables, kept for the callers that already used them
# --------------------------------------------------------------------------- #
ACTION_SCHEMA = {spec.name: spec for spec in ACTION_SPECS}

ACTION_GROUPS = {
    name: group
    for group, entries in ACTION_CATALOG.items()
    for name, _summary in entries
}

# The actions that hold other actions, in catalog order.
BLOCK_ACTIONS = [
    name for group, entries in ACTION_CATALOG.items() for name, _ in entries
    if ACTION_SCHEMA[name].is_block
]

# Actions that target exactly one element (By + locator).  Shared by the
# editor, the actions list and the executor so they never drift apart.
SINGLE_ELEMENT_ACTIONS = [
    "Type_Text", "Press_Element", "Double_Click_Element",
    "Right_Click_Element", "Hover_Over_Element", "Select_Dropdown_Option",
    "Check_Box", "Upload_File", "Scroll_to_Element", "Get_Element_Text",
    "Get_Element_Attribute", "Wait_for_Element_Visible",
    "Wait_for_Element_Clickable", "Wait_for_Element_Invisible",
    "Wait_for_Element_Stale", "Press_Key", "Save_Element_to_Disk",
    "Extract_Table_Data", "Assert_Element_Exists",
]

# Deprecated: kept so older imports keep working.
ELEMENT_ACTIONS = list(SINGLE_ELEMENT_ACTIONS)


def _param_triple(param: Param) -> tuple:
    """The (key, label, options) shape the palette already consumes."""
    options = param.options
    if callable(options):
        try:
            options = options()
        except Exception:
            options = None
    return (param.key, param.label, list(options) if options else None)


# Every action's settings as (key, label, options), for the palette.
ACTION_PARAMETERS = {
    spec.name: [_param_triple(param) for param in spec.params]
    for spec in ACTION_SPECS
}


def action_parameters(name):
    """The settings an action takes, with what each one is for.

    Returns a list of tuples: (key, label, options) where options is a list of
    valid values or None if the parameter accepts free-form input.
    """
    spec = ACTION_SCHEMA.get(name)
    if spec is None:
        return []
    return [_param_triple(param) for param in spec.params]


# --------------------------------------------------------------------------- #
# Reading the schema
# --------------------------------------------------------------------------- #
def get_spec(name) -> ActionSpec | None:
    """Everything known about one action, or None."""
    return ACTION_SCHEMA.get(name)


def action_spec(name) -> ActionSpec | None:
    """Alias of :func:`get_spec`, for callers that read better this way."""
    return ACTION_SCHEMA.get(name)


def spec_names() -> list:
    """Every action name, in catalog order."""
    return [spec.name for spec in ACTION_SPECS]


def param_options(param: Param) -> list:
    """The list of accepted words for a setting, resolving dynamic lists."""
    options = param.options
    if callable(options):
        try:
            options = options()
        except Exception:
            options = None
    return list(options) if options else []


def param_defaults(name) -> dict:
    """The settings an action gets when nothing is filled in."""
    spec = ACTION_SCHEMA.get(name)
    if spec is None:
        return {}
    return {
        param.key: (list(param.default) if isinstance(param.default, list)
                    else param.default)
        for param in spec.params
        if param.default not in (None, "")
    }


def normalize_action(action: dict) -> dict:
    """Fill in defaults and translate the spellings of older projects.

    Returns a new dictionary; the action passed in is not changed.
    """
    if not isinstance(action, dict):
        return action
    spec = ACTION_SCHEMA.get(action.get("name", ""))
    if spec is None:
        return dict(action)

    normalized = dict(action)
    for param in spec.params:
        for alias in param.aliases:
            if alias in normalized and param.key not in normalized:
                normalized[param.key] = normalized.pop(alias)
        if param.upgrade is not None and param.key in normalized:
            normalized[param.key] = param.upgrade(normalized[param.key])
        if param.key not in normalized or normalized[param.key] in (None, ""):
            if param.default not in (None, ""):
                normalized[param.key] = (
                    list(param.default) if isinstance(param.default, list)
                    else param.default)
        # A variable reference has one written form: "@name" when the
        # setting keeps its marker, the bare name otherwise.
        value = normalized.get(param.key)
        if param.type is ParamType.VARIABLE and isinstance(value, str):
            clean = value.strip().lstrip("@")
            normalized[param.key] = (
                "@" + clean if clean and param.ref_prefix == "@" else clean)

    # A setting hidden by the form's rules is not part of the action.  The
    # content variable only means something when the source is a variable.
    if spec.name == "Extract_Fields_with_AI" \
            and normalized.get("source") != "variable":
        normalized["content"] = ""
    return normalized


def _blank(value) -> bool:
    """Whether a setting holds nothing, including an empty list or dict."""
    if value is None:
        return True
    if isinstance(value, (list, dict)):
        return not value
    return not str(value).strip()


def validate_action(action: dict, only=None, variables=None) -> list:
    """What is missing or wrong with an action, as readable sentences.

    An empty list means it can run.  When ``only`` names some settings, only
    those are looked at: that is how an edit of one field is checked without
    holding an older action to rules it never knew.

    When ``variables`` is given, a picked variable is checked against the
    types the setting accepts.  A destination that does not exist yet is
    allowed: the action may be what creates it.
    """
    if not isinstance(action, dict):
        return ["An action must be a dictionary."]
    name = str(action.get("name") or "")
    spec = ACTION_SCHEMA.get(name)
    if spec is None:
        return [f"There is no action called \"{name}\"."]

    wanted = None if only is None else set(only)

    def wanted_key(key):
        return wanted is None or key in wanted

    problems = []
    for param in spec.params:
        if not wanted_key(param.key):
            continue
        raw = action.get(param.key, "")
        if _blank(raw):
            if param.required:
                problems.append(f"\"{param.label}\" is required.")
            continue
        if isinstance(raw, list):
            # A list is already in the shape the action stores; the words of
            # a fixed list do not apply to it.  The shape itself still does.
            if param.type is ParamType.FIELD_LIST:
                if any(not isinstance(item, dict)
                       or not str(item.get("name") or "").strip()
                       for item in raw):
                    problems.append(
                        f"\"{param.label}\" needs a name for every field.")
            elif param.type is ParamType.FILE_LIST:
                if any(not str(item).strip() for item in raw):
                    problems.append(
                        f"\"{param.label}\" has an empty attachment.")
            continue
        if isinstance(raw, dict):
            continue

        text = str(raw).strip()
        if param.type is ParamType.VARIABLE:
            reference = text.lstrip("@")
            if not reference:
                problems.append(
                    f"\"{param.label}\" is not a variable name.")
                continue
            if variables is not None and param.accepts:
                base, path = split_var_path(reference)
                if base in variables:
                    try:
                        value = (walk_path(variables[base], path)
                                 if path else variables[base])
                    except (KeyError, IndexError, TypeError):
                        # A sub-item that cannot be followed here is left to
                        # the run; the type of the whole variable is still
                        # checked when the path is empty.
                        value = None
                    if value is not None \
                            and not isinstance(value, param.accepts):
                        wanted_types = " / ".join(
                            item.__name__ for item in param.accepts)
                        problems.append(
                            f"\"{param.label}\" needs a {wanted_types} "
                            f"variable, but \"@{reference}\" is "
                            f"{type(value).__name__}.")
            continue

        if text.startswith("@"):
            # A fixed choice or a switch cannot be a variable.  Other kinds
            # treat a leading @ as literal text: Python decorators and JSON
            # both start that way.
            if not param.allows_variable and param.type in (
                    ParamType.SELECT, ParamType.KEY, ParamType.BOOLEAN):
                problems.append(
                    f"\"{param.label}\" does not take a variable.")
            continue
        options = param_options(param)
        if param.type in (ParamType.SELECT, ParamType.KEY) and options:
            if text not in options:
                problems.append(
                    f"\"{param.label}\" must be one of: "
                    + ", ".join(str(option) for option in options) + ".")
        elif param.type == ParamType.INTEGER:
            try:
                int(text)
            except ValueError:
                problems.append(f"\"{param.label}\" must be a whole number.")
        elif param.type == ParamType.NUMBER:
            try:
                float(text)
            except ValueError:
                problems.append(f"\"{param.label}\" must be a number.")

    if name == "Extract_Fields_with_AI" and (
            wanted is None or wanted & {"source", "content"}):
        if action.get("source") == "variable" \
                and _blank(action.get("content")):
            problems.append(
                "\"Content Variable\" is required when reading from a variable.")

    if name == "Math_Operation" and variables is not None \
            and (wanted is None or "assignment" in wanted):
        # The target is written inside the assignment, so it is checked
        # here rather than by a row of its own.
        target = str(action.get("assignment") or "").partition("=")[0]
        target = target.strip().lstrip("@")
        if target:
            base, path = split_var_path(target)
            if base in variables:
                try:
                    value = (walk_path(variables[base], path)
                             if path else variables[base])
                except (KeyError, IndexError, TypeError):
                    value = None
                if value is not None and not isinstance(value, (int, float)):
                    problems.append(
                        f"\"Assignment\" needs a whole number or decimal "
                        f"variable, but \"@{target}\" is "
                        f"{type(value).__name__}.")
    return problems


def check_schema() -> list:
    """The schema's own consistency, as a list of problems.

    Called by the tests; also runs at import so a half-added action is caught
    the moment the app starts rather than when a user picks it.
    """
    problems = []

    catalog_names = [name for entries in ACTION_CATALOG.values()
                     for name, _ in entries]
    schema_names = list(ACTION_SCHEMA)
    if catalog_names != schema_names:
        missing = [n for n in catalog_names if n not in ACTION_SCHEMA]
        extra = [n for n in schema_names if n not in catalog_names]
        if missing:
            problems.append(f"Actions with no spec: {missing}")
        if extra:
            problems.append(f"Specs not in the catalog: {extra}")
        if set(catalog_names) == set(schema_names):
            problems.append("The schema order does not match the catalog.")

    for spec in ACTION_SPECS:
        if ACTION_GROUPS.get(spec.name) != spec.group:
            problems.append(
                f"{spec.name}: group is \"{spec.group}\" but the catalog "
                f"says \"{ACTION_GROUPS.get(spec.name)}\".")
        if not spec.summary:
            problems.append(f"{spec.name}: no summary.")
        if spec.kind not in ("leaf", "block"):
            problems.append(f"{spec.name}: unknown kind \"{spec.kind}\".")
        if spec.is_block and not spec.block_role:
            problems.append(f"{spec.name}: a block needs a block_role.")
        if not spec.is_block and spec.block_role:
            problems.append(f"{spec.name}: a leaf cannot have a block_role.")

        seen = set()
        for param in spec.params:
            if param.key in seen:
                problems.append(f"{spec.name}: duplicate key \"{param.key}\".")
            seen.add(param.key)
            if not param.label:
                problems.append(f"{spec.name}.{param.key}: no label.")
            if param.type in (ParamType.SELECT, ParamType.KEY) \
                    and param.options is None and not param.options_from:
                problems.append(
                    f"{spec.name}.{param.key}: {param.type.value} needs options.")
            if param.type == ParamType.INTEGER and param.default not in (None, ""):
                try:
                    int(str(param.default))
                except ValueError:
                    problems.append(
                        f"{spec.name}.{param.key}: default is not a whole number.")
            if param.type == ParamType.NUMBER and param.default not in (None, ""):
                try:
                    float(str(param.default))
                except ValueError:
                    problems.append(
                        f"{spec.name}.{param.key}: default is not a number.")
            options = param_options(param)
            if options and param.default not in (None, "") \
                    and str(param.default) not in [str(o) for o in options]:
                problems.append(
                    f"{spec.name}.{param.key}: default \"{param.default}\" "
                    "is not one of its options.")
            if param.widget and param.widget not in DIALOG_WIDGETS:
                problems.append(
                    f"{spec.name}.{param.key}: unknown dialog widget "
                    f"\"{param.widget}\".")
            if not isinstance(param.section, str) \
                    or not isinstance(param.empty_label, str):
                problems.append(
                    f"{spec.name}.{param.key}: section and empty_label must "
                    "be text.")

        for param in spec.params:
            for condition in param.visible_when:
                if not isinstance(condition, (tuple, list)) \
                        or len(condition) != 2:
                    problems.append(
                        f"{spec.name}.{param.key}: visible_when needs "
                        "(key, values) pairs.")
                    continue
                key, allowed = condition
                if key not in seen:
                    problems.append(
                        f"{spec.name}.{param.key}: visible_when names "
                        f"\"{key}\", which is not a setting here.")
                if isinstance(allowed, str):
                    allowed = (allowed,)
                if not allowed:
                    problems.append(
                        f"{spec.name}.{param.key}: visible_when needs at "
                        "least one value.")

    for name in SINGLE_ELEMENT_ACTIONS:
        spec = ACTION_SCHEMA.get(name)
        if spec is None:
            problems.append(f"Element action with no spec: {name}")
            continue
        if spec.param("locator_strategy") is None:
            problems.append(f"{name}: element action without locator_strategy.")

    for name in BLOCK_ACTIONS:
        if not ACTION_SCHEMA[name].is_block:
            problems.append(f"{name}: listed as a block but is not one.")
    return problems


_SCHEMA_PROBLEMS = check_schema()
if _SCHEMA_PROBLEMS:
    raise RuntimeError(
        "The action schema is inconsistent:\n  - "
        + "\n  - ".join(_SCHEMA_PROBLEMS))
