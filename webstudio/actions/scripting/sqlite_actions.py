# -*- coding: utf-8 -*-
"""SQLite actions that operate on a database inside the run."""

import json
import os
import sqlite3

from webstudio.actions.registry import action
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)

SQLITE_PARAMS = (
    Param("database", "Database File", ParamType.PATH,
          default="data.db", placeholder="data.db",
          help="Run path of the SQLite database, such as data.db or "
               "reports/orders.db. A plain relative name is created inside "
               "the run sandbox; an existing absolute project file is copied "
               "into the run on first use. Use Save_to_Disk to copy the "
               "database back out."),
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
)

QUERY_SPEC = ActionSpec(
    "SQLite_Query", "Web & Databases",
    "Run one SQL statement that returns rows and save them as a list of "
    "dictionaries keyed by column name. The database file is opened as a "
    "writable copy inside the run, so reads use the run copy rather than the "
    "original file.",
    (*SQLITE_PARAMS,
     save_to("Save rows into variable name", default="query_result")),
    catalog_summary="Run a SQLite query and save rows as dictionaries",
    notes="Writes to 'query_result' by default. SQL is literal text, so bind "
          "values with ? and a JSON list or :name and a JSON object in "
          "Parameters instead of inserting @variables into the SQL. The "
          "database path is copied into the run on first use. This action "
          "does not commit, so use SQLite_Execute for INSERT, UPDATE, DELETE, "
          "or schema changes; use Save_to_Disk to export the run copy after "
          "SQLite_Execute changes it. A SQL error fails the action.",
)

EXECUTE_SPEC = ActionSpec(
    "SQLite_Execute", "Web & Databases",
    "Run one SQLite INSERT, UPDATE, DELETE, or schema statement and commit it "
    "immediately. Saves a dictionary with rows_affected and last_insert_id, "
    "and works on a writable copy of the database inside the run.",
    (*SQLITE_PARAMS,
     save_to("Save result into variable name", default="execute_result")),
    catalog_summary="Run and commit a SQLite write statement",
    notes="Writes a dictionary with 'rows_affected' and 'last_insert_id' to "
          "'execute_result' by default. Each call opens the copied database, "
          "runs one statement, and commits before closing, so later actions "
          "see the change but the original file is untouched until "
          "Save_to_Disk exports the run copy. A failure raises and changes "
          "from that statement are not committed. Statements such as INSERT "
          "are not safe to repeat blindly, so enable retries only when the "
          "SQL is guarded against duplicates.",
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


def _connect(ctx):
    path = ctx.vfs.runtime_path(resolve_path(
        ctx.action.get("database") or "data.db",
        ctx.runtime_vars, ctx.pw), copy=True)
    local = ctx.vfs.local(path)
    os.makedirs(os.path.dirname(local), exist_ok=True)
    return sqlite3.connect(local)


def _query(ctx):
    connection = _connect(ctx)
    try:
        cursor = connection.execute(
            str(ctx.action.get("sql") or ""), _params(ctx))
        columns = [item[0] for item in cursor.description or ()]
        rows = [
            {name: row[index] for index, name in enumerate(columns)}
            for row in cursor.fetchall()
        ]
    finally:
        connection.close()
    ctx.runtime_vars[ctx.dest("save_to", "query_result")] = rows
    ctx.notify()


def _execute(ctx):
    connection = _connect(ctx)
    try:
        cursor = connection.execute(
            str(ctx.action.get("sql") or ""), _params(ctx))
        connection.commit()
        result = {
            "rows_affected": cursor.rowcount,
            "last_insert_id": cursor.lastrowid,
        }
    finally:
        connection.close()
    ctx.runtime_vars[ctx.dest("save_to", "execute_result")] = result
    ctx.notify()


QUERY_ACTION = action(QUERY_SPEC, run=_query)
EXECUTE_ACTION = action(EXECUTE_SPEC, run=_execute)
