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
          default="data.db",
          help="A run path. Use Save_to_Disk to copy the database out."),
    Param("sql", "SQL", ParamType.CODE,
          placeholder="SELECT * FROM orders WHERE status = ?"),
    Param("parameters", "Parameters", ParamType.TEXT,
          required=False, default="",
          placeholder='["paid"] or {"status": "paid"}',
          help="Optional JSON list or object for ? or :name bindings."),
)

QUERY_SPEC = ActionSpec(
    "SQLite_Query", "Scripting & Automation",
    "Run a SELECT query and save the rows",
    (*SQLITE_PARAMS,
     save_to("Save rows into variable name", default="query_result")),
)

EXECUTE_SPEC = ActionSpec(
    "SQLite_Execute", "Scripting & Automation",
    "Run an INSERT, UPDATE, DELETE or other SQL statement",
    (*SQLITE_PARAMS,
     save_to("Save result into variable name", default="execute_result")),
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
