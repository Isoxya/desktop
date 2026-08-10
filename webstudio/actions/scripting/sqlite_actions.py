# -*- coding: utf-8 -*-
"""SQLite actions that stage a file value in a temporary directory."""

import json
import os
import shutil
import sqlite3
import tempfile
from contextlib import contextmanager

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.variables import FileValue

SQLITE_PARAMS = (
    Param("database", "Database Variable", ParamType.VARIABLE,
          required=False, default="", ref_prefix="@", placeholder="@database",
          accepts=(FileValue,),
          help="Optional file value holding the SQLite database, written as "
               "@name. Leave empty to start a new database and use New "
               "Database Name. The database is staged in a private temporary "
               "file for the call and saved back as a file value; no user "
               "path is exposed to the workflow."),
    Param("database_name", "New Database Name", ParamType.TEXT,
          required=False, default="database.db", placeholder="database.db",
          help="Name used when Database Variable is empty. It is display "
               "metadata on the new file value, not a path on disk."),
    Param("sql", "SQL", ParamType.CODE,
          placeholder="SELECT * FROM orders WHERE status = ?",
          help="One SQL statement. For SQLite_Query use a statement that "
               "returns rows, such as SELECT * FROM orders WHERE status = ?. "
               "For SQLite_Execute use INSERT, UPDATE, DELETE, CREATE, or "
               "another write statement. Bind values through Parameters; SQL "
               "text is not expanded and @variables are not inserted into it."),
    Param("parameters", "Parameters", ParamType.TEXT,
          required=False, default="",
          placeholder='["paid"] or {"status": "paid"}',
          help="JSON list for ? placeholders, for example [\"paid\", 10], or "
               "a JSON object for :name placeholders, for example "
               "{\"status\": \"paid\"}. The whole setting may be an "
               "@variable holding the list or object. Leave empty when the "
               "SQL has no placeholders."),
    Param("save_database_to", "Save Database Variable",
          ParamType.VARIABLE, default="database", ref_prefix="@",
          placeholder="@database",
          help="Variable that receives the updated database as a file value. "
               "Use the same @name as Database Variable to update it in "
               "place. The default is database."),
)

QUERY_SPEC = ActionSpec(
    "SQLite_Query", "Web & Databases",
    "Run one SQL statement that returns rows and save them as a list of "
    "dictionaries keyed by column name. The database is staged from a file "
    "value in a private temporary file for the call.",
    (*SQLITE_PARAMS,
     save_to("Save rows into variable name", default="query_result")),
    catalog_summary="Run a SQLite query and save rows as dictionaries",
    notes="Writes to 'query_result' by default. SQL is literal text, so bind "
          "values with ? and a JSON list or :name and a JSON object in "
          "Parameters instead of inserting @variables into the SQL. Database "
          "Variable is a file value; leave it empty to start a new database. "
          "The updated database is saved to Save Database Variable, default "
          "database. This action does not commit, so use SQLite_Execute for "
          "INSERT, UPDATE, DELETE, or schema changes. A SQL error fails the "
          "action.",
)

EXECUTE_SPEC = ActionSpec(
    "SQLite_Execute", "Web & Databases",
    "Run one SQLite INSERT, UPDATE, DELETE, or schema statement and commit it "
    "immediately. Saves a dictionary with rows_affected and last_insert_id, "
    "and writes the updated database back as a file value.",
    (*SQLITE_PARAMS,
     save_to("Save result into variable name", default="execute_result")),
    catalog_summary="Run and commit a SQLite write statement",
    notes="Writes a dictionary with 'rows_affected' and 'last_insert_id' to "
          "'execute_result' by default. The database file value is staged in a "
          "private temporary file, the statement is committed, and the bytes "
          "are saved back to Save Database Variable, default database. Use "
          "the same @name in Database Variable and Save Database Variable to "
          "update it in place. A failure raises and changes from that "
          "statement are not committed. Statements such as INSERT are not "
          "safe to repeat blindly, so enable retries only when the SQL is "
          "guarded against duplicates.",
)


def _params(ctx):
    raw = resolve_val(
        ctx.action.get("parameters", ""), ctx.runtime_vars, ctx.pw)
    if isinstance(raw, (list, dict)):
        return raw
    text = str(raw or "").strip()
    if not text:
        return ()
    try:
        value = json.loads(text)
    except (TypeError, ValueError) as exc:
        raise ValueError(
            "SQLite parameters must be a JSON list or object.") from exc
    if isinstance(value, (list, dict)):
        return value
    raise ValueError("SQLite parameters must be a JSON list or object.")


def _safe_name(value):
    name = os.path.basename(str(value or "").replace("\\", "/"))
    return name if name and name not in (".", "..") else "database.db"


def _source_value(ctx):
    """The file value and the hidden key used for a legacy literal name."""
    raw = str(ctx.action.get("database") or "").strip()
    legacy_key = None
    if raw and not raw.startswith("@"):
        # Old projects stored a bare run name such as ``data.db``.  Keep that
        # workflow in run-scoped state, never in the project's variables.
        legacy_key = raw
        value = ctx.flow.legacy_databases.get(legacy_key)
    else:
        value = resolve_path(raw, ctx.runtime_vars, ctx.pw) if raw else None
    if value is not None and not isinstance(value, FileValue):
        raise TypeError(
            "SQLite Database must be a file value or a legacy database name.")
    return value, legacy_key


@contextmanager
def _staged_database(ctx):
    value, legacy_key = _source_value(ctx)
    name = _safe_name(value.name if value is not None
                      else ctx.action.get("database_name") or "database.db")
    directory = tempfile.mkdtemp(prefix="webstudio-sqlite-")
    path = os.path.join(directory, name)
    try:
        if value is not None:
            with value.open() as source, open(path, "wb") as target:
                shutil.copyfileobj(source, target)
        connection = sqlite3.connect(path)
        try:
            yield connection, name, legacy_key
        finally:
            connection.close()
            with open(path, "rb") as handle:
                data = handle.read()
        updated = FileValue.from_bytes(name, data)
        if legacy_key is not None:
            ctx.flow.legacy_databases[legacy_key] = updated
        destination = str(ctx.action.get("save_database_to") or "").strip()
        if destination:
            from webstudio.actions.runtime.values import set_variable_target
            set_variable_target(
                destination, updated, ctx.runtime_vars, ctx.pw,
                action_name="Save Database")
    finally:
        shutil.rmtree(directory, ignore_errors=True)


def _query(ctx):
    with _staged_database(ctx) as (connection, _name, _legacy):
        cursor = connection.execute(
            str(ctx.action.get("sql") or ""), _params(ctx))
        columns = [item[0] for item in cursor.description or ()]
        rows = [
            {name: row[index] for index, name in enumerate(columns)}
            for row in cursor.fetchall()
        ]
    ctx.runtime_vars[ctx.dest("save_to", "query_result")] = rows
    ctx.notify()


def _execute(ctx):
    with _staged_database(ctx) as (connection, _name, _legacy):
        cursor = connection.execute(
            str(ctx.action.get("sql") or ""), _params(ctx))
        connection.commit()
        result = {
            "rows_affected": cursor.rowcount,
            "last_insert_id": cursor.lastrowid,
        }
    ctx.runtime_vars[ctx.dest("save_to", "execute_result")] = result
    ctx.notify()


QUERY_ACTION = action(QUERY_SPEC, run=_query)
EXECUTE_ACTION = action(EXECUTE_SPEC, run=_execute)
