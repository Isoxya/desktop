# -*- coding: utf-8 -*-
"""The kinds of value a project variable can hold.

A variable is a name and a Python value.  This package is the single source of
truth for that value: which types can be made, how a typed line becomes a
value, how a value is described, where one sits inside a container, and how a
``@reference`` is read.  The command palette, the variable list and the dialog
builder all read from here.

The implementation lives in one module per concern:

* :mod:`webstudio.variables.names` -- names and what is wrong with one
* :mod:`webstudio.variables.types` -- kinds, parsing and describing values
* :mod:`webstudio.variables.references` -- ``@path`` parsing and formatting
* :mod:`webstudio.variables.containers` -- lists with remembered item names
* :mod:`webstudio.variables.paging` -- paging large containers for the UI
* :mod:`webstudio.variables.tree` -- finding variables, adding into
  containers, and walking a value along a path
"""

from webstudio.variables.containers import (
    as_variable_lists, append_list_item, insert_list_item, list_item_name,
    list_names, pop_list_item, VariableList,
)
from webstudio.variables.errors import VariableError
from webstudio.variables.file_value import (
    ArchiveMemberBlobSource, BlobCache, BlobError, BlobIntegrityError,
    BlobMissingError, BlobRef, BlobResolver, BlobSource, FileValue, MemoryBlob,
    PathBlobSource, ProjectBlobStore, RunBlobStore, app_blob_cache,
    decode_file_values, encode_file_values, file_from_path, folder_from_path,
    is_file_descriptor,
)
from webstudio.variables.names import (
    name_from_path, name_problem, needs_value, normalize_name,
)
from webstudio.variables.references import (
    creation_target, format_path, path_parts, reference_parts, reference_span,
    split_var_path, VariableRef,
)
from webstudio.variables.tree import (
    VariablePathError, find_variable, holds_value, path_to, variable_add_target,
    walk, walk_path,
)
from webstudio.secrets.values import (
    SecretRef, SecretStr, is_secret, secret_display, secret_key,
)
from webstudio.variables.types import (
    base_type, BY_NAME, COMMAND_TYPE_NAMES, describe, FILE_TYPE_MENU,
    FILE_TYPE_NAMES, menu_index, menu_index_for_value, parse_like,
    parse_value, parses, parses_like, type_class_label, type_label,
    type_names, type_from_menu, TYPE_MENU_LABELS, TYPE_NAMES,
    value_choices, value_choices_for, VariableType, VARIABLE_TYPES,
)

__all__ = [
    "VariableError", "VariableList", "VariableType", "VariableRef",
    "FileValue", "BlobRef", "BlobSource", "MemoryBlob", "PathBlobSource",
    "BlobCache", "RunBlobStore", "ProjectBlobStore", "BlobResolver",
    "ArchiveMemberBlobSource", "app_blob_cache", "file_from_path",
    "folder_from_path",
    "BlobError", "BlobMissingError", "BlobIntegrityError",
    "encode_file_values", "decode_file_values", "is_file_descriptor",
    "SecretRef", "SecretStr", "is_secret", "secret_display", "secret_key",
    "VARIABLE_TYPES", "BY_NAME", "TYPE_NAMES", "FILE_TYPE_NAMES",
    "COMMAND_TYPE_NAMES", "FILE_TYPE_MENU", "TYPE_MENU_LABELS",
    "type_names", "type_label", "type_class_label", "base_type",
    "type_from_menu", "menu_index", "menu_index_for_value",
    "value_choices_for",
    "value_choices", "parse_value", "parse_like", "parses", "parses_like",
    "needs_value", "describe", "normalize_name", "name_problem",
    "name_from_path",
    "path_parts", "reference_parts", "reference_span", "format_path",
    "creation_target", "split_var_path", "as_variable_lists", "list_names",
    "list_item_name", "insert_list_item", "append_list_item",
    "pop_list_item", "path_to", "walk", "walk_path", "holds_value",
    "VariablePathError", "find_variable", "variable_add_target",
]
