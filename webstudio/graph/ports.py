# -*- coding: utf-8 -*-
"""What one action reads and writes.

The inputs of a card are the variables the action reads, and its outputs the
variables it writes.  They are found from the action's schema: a setting that
names a variable to fill (``save_to`` and friends) is an output, a setting
that names a variable to use is an input, and any ``@variable`` written inside
a text, expression or condition is an input too.
"""

from dataclasses import dataclass, field

from webstudio.graph.refs import (
    Access, parse_access, scan_expression, scan_text,
)

TEXT = "text"
NUMBER = "number"
BOOL = "bool"
DICT = "dict"
LIST = "list"
FILE = "file"
ANY = "any"

# Settings whose value names the variable the action fills in.
_OUTPUT_KEYS = frozenset(("destination", "item_var", "index_var", "key_var"))


@dataclass(frozen=True)
class Output:
    """A variable (or part of one) an action writes."""

    access: Access
    kind: str = ANY
    # "set" gives the variable a value; "delete" removes it.
    mode: str = "set"


@dataclass
class ActionIO:
    reads: list = field(default_factory=list)
    writes: list = field(default_factory=list)
    # Things the picture cannot know, shown as a hint on the card.
    notes: list = field(default_factory=list)


# What an output holds, where the action's own schema does not say.
_KINDS = {
    ("Parse_CSV", "save_to"): LIST,
    ("Extract_Table_Data", "save_to"): LIST,
    ("API_Call", "save_headers_to"): DICT,
    ("API_Call", "save_cookies_to"): DICT,
    ("API_Call", "save_status_to"): NUMBER,
    ("Run_Shell_Command_Script", "save_exit_code"): NUMBER,
    ("Run_Shell_Command_Script", "save_to"): TEXT,
    ("Run_Shell_Command_Script", "save_stderr"): TEXT,
    ("Try_Catch", "save_to"): TEXT,
    ("Try_Catch", "save_error_code"): TEXT,
    ("Try_Catch", "save_error_details"): DICT,
    ("Extract_Fields_with_AI", "save_to"): DICT,
    ("Wait_for_Download", "save_info_to"): DICT,
    ("File_Info", "save_to"): DICT,
    ("Get_Element_Text", "save_to"): TEXT,
    ("Get_Element_Attribute", "save_to"): TEXT,
    ("Get_Page_Title", "save_to"): TEXT,
    ("Get_Current_URL", "save_to"): TEXT,
    ("Prompt_AI", "save_to"): TEXT,
    ("Ask_User", "save_to"): TEXT,
    ("Take_Screenshot", "save_to"): FILE,
    ("Wait_for_Download", "save_to"): FILE,
    ("Write_Text_File", "save_to"): FILE,
    ("Write_Binary_File", "save_to"): FILE,
    ("For_Each", "index_var"): NUMBER,
    ("For_Each", "key_var"): TEXT,
}


def is_output_param(param):
    """Whether a variable setting names the variable the action fills in."""
    return (param.key.startswith("save_") or param.key in _OUTPUT_KEYS
            or param.key == "assignment")


def _list_kind(action):
    operation = str(action.get("operation") or "Length")
    if operation in ("Length", "Index Of", "Sum"):
        return NUMBER
    if operation == "Contains":
        return BOOL
    if operation == "Remove At":
        return ANY
    return LIST


def _dictionary_kind(action):
    operation = str(action.get("operation") or "Get")
    if operation in ("Keys", "Values"):
        return LIST
    if operation == "Merge":
        return DICT
    if operation == "Has Key":
        return BOOL
    if operation == "Length":
        return NUMBER
    return ANY


_KIND_FUNCTIONS = {
    ("List_Operation", "save_to"): _list_kind,
    ("Dictionary_Operation", "save_to"): _dictionary_kind,
}


def kind_of_literal(text):
    """The kind a typed-in value (the right side of an assignment) has."""
    text = str(text or "").strip()
    if not text:
        return ANY
    if text.startswith("{"):
        return DICT
    if text.startswith("["):
        return LIST
    if text.lower() in ("true", "false"):
        return BOOL
    if text[0] in "\"'":
        return TEXT
    if text.startswith("@") or text.startswith("="):
        return ANY
    try:
        float(text)
        return NUMBER
    except ValueError:
        return TEXT


def kind_of_value(value):
    """The kind a real value (a project variable) has."""
    if isinstance(value, bool):
        return BOOL
    if isinstance(value, (int, float)):
        return NUMBER
    if isinstance(value, str):
        return TEXT
    if isinstance(value, dict):
        return DICT
    if isinstance(value, (list, tuple)):
        return LIST
    if type(value).__name__ in ("FileValue", "FileHandle"):
        return FILE
    return ANY


def value_size(value):
    """``{3}`` for a dictionary of three keys, ``[12]`` for a list of twelve."""
    if isinstance(value, dict):
        return "{%d}" % len(value)
    if isinstance(value, (list, tuple)):
        return "[%d]" % len(value)
    return ""


def output_kind(action, key):
    name = action.get("name", "")
    function = _KIND_FUNCTIONS.get((name, key))
    if function is not None:
        return function(action)
    return _KINDS.get((name, key), ANY)


def _split_assignment(text):
    from webstudio.actions.runtime.values import split_set_assignment

    return split_set_assignment(str(text or ""))


def _assignment(action, io):
    pieces = _split_assignment(action.get("assignment"))
    if pieces is None:
        return
    target, value = pieces
    access = parse_access(target.strip().lstrip("@"), "assignment")
    if access is not None:
        kind = NUMBER if action.get("name") == "Math_Operation" \
            else kind_of_literal(value)
        io.writes.append(Output(access, kind))
    # A target such as ``items[@i]`` reads ``@i`` as well.
    io.reads.extend(scan_text(target, "assignment"))
    io.reads.extend(scan_expression(value, "assignment"))


def _lines(text):
    for line in str(text or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            yield line


def _output(action, param, io):
    value = str(action.get(param.key) or "").strip().lstrip("@")
    if not value:
        value = str(param.default or "").strip().lstrip("@")
    if not value:
        return
    if value.startswith("="):
        io.reads.extend(scan_expression(value[1:], param.key))
        io.notes.append("Writes a variable chosen while running")
        return
    access = parse_access(value, param.key)
    if access is not None:
        io.writes.append(Output(access, output_kind(action, param.key)))


def _input(action, param, io):
    value = str(action.get(param.key) or "").strip()
    if not value:
        return
    if value.startswith("="):
        io.reads.extend(scan_expression(value[1:], param.key))
        return
    access = parse_access(value.lstrip("@"), param.key)
    if access is not None:
        io.reads.append(access)


def analyze(action, spec=None):
    """The variables ``action`` reads and writes."""
    from webstudio.actions.registry import get_spec
    from webstudio.actions.spec import ParamType

    io = ActionIO()
    name = action.get("name", "")
    spec = spec if spec is not None else get_spec(name)
    if spec is None:
        return io
    if name in ("Set_Variable", "Math_Operation"):
        _assignment(action, io)
        return io

    for param in spec.params:
        value = action.get(param.key, param.default)
        if param.type is ParamType.VARIABLE:
            if is_output_param(param):
                _output(action, param, io)
            else:
                _input(action, param, io)
        elif param.type in (ParamType.EXPRESSION, ParamType.CONDITION):
            io.reads.extend(scan_expression(value, param.key))
        elif param.widget == "subflow_arguments":
            for line in _lines(value):
                _name, _eq, argument = line.partition("=")
                io.reads.extend(scan_text(argument, param.key))
        elif param.widget == "variables":
            for line in _lines(value):
                access = parse_access(line.lstrip("@"), param.key)
                if access is not None:
                    io.reads.append(access)
        elif param.type is ParamType.FILE_LIST:
            for line in _lines(value):
                access = parse_access(line.lstrip("@"), param.key)
                if access is not None:
                    io.reads.append(access)
        elif param.locator:
            # XPath and CSS use "@" themselves (``//button[@id='buy']``).
            # They support a variable only as the whole value, which is also
            # how the runtime resolves them, so never scan embedded "@name".
            text = str(value or "").strip()
            if text.startswith("@"):
                access = parse_access(text.lstrip("@"), param.key)
                if access is not None:
                    io.reads.append(access)
        elif param.type is ParamType.CODE:
            if name == "Run_Python_Code":
                io.notes.append("Python code reads and writes variables "
                                "inside the script")
            else:
                io.reads.extend(scan_text(value, param.key))
        elif param.type in (ParamType.SELECT, ParamType.BOOLEAN):
            continue
        else:
            io.reads.extend(scan_text(value, param.key))

    if name == "Delete_Variable":
        # The variable is read, then removed.
        for access in list(io.reads):
            io.writes.append(Output(access, ANY, "delete"))
    elif name == "Move_Variable":
        source = [a for a in io.reads if a.param == "source"]
        for access in source:
            io.writes.append(Output(access, ANY, "delete"))
    io.reads = _unique(io.reads)
    return io


def _unique(accesses):
    # One port per variable, but every setting that reads it must stay on
    # that port.  Deduplicating on (root, path) alone drops all but the first
    # param, so the other rows look unwired even though they hold @d.
    seen = set()
    result = []
    for access in accesses:
        key = (access.root, access.path, access.param)
        if key not in seen:
            seen.add(key)
            result.append(access)
    return result
