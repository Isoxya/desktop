# -*- coding: utf-8 -*-
"""The Run_Python_Code action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
        "Run_Python_Code", "Scripting",
        "Run inline Python that reads and writes the workflow's variables "
        "dictionary. Isolated mode runs in a separate process with JSON "
        "variables, a timeout, and a memory limit; Trusted Mode runs "
        "in-process with live app and browser objects and no sandbox.",
        (
            Param("code", "Python Code", ParamType.CODE,
                  placeholder="variables['total'] = 1 + 2",
                  help="Python source executed with a 'variables' dictionary "
                       "preloaded along with os, sys, re, json, time, "
                       "datetime, random, hashlib, pathlib, glob, and shutil. "
                       "Assign into variables['name'] to change a workflow "
                       "variable and del variables['name'] to remove one. In "
                       "isolated mode, printed output is captured only for "
                       "error details. Isolated mode provides no driver or "
                       "app objects.",
                  danger=True),
            Param("trusted", "Trusted Mode", ParamType.BOOLEAN,
                  required=False, default=False, danger=True,
                  help="False runs isolated in a separate process with a JSON "
                       "variable snapshot, timeout, and memory limit. True "
                       "runs in this app's process with live browser and app "
                       "objects and the 'driver' name; timeout and memory "
                       "limit are ignored. Enable only for code you fully "
                       "trust."),
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default=30.0, placeholder="30",
                  help="Seconds before the isolated process group is stopped "
                       "and the action fails; 0 waits indefinitely and empty "
                       "falls back to 30. Ignored in Trusted Mode. Default "
                       "30."),
            Param("memory_limit_mb", "Memory Limit (MB)", ParamType.INTEGER,
                  required=False, default=256, placeholder="256",
                  help="Maximum address space in megabytes for the isolated "
                       "process; 0 disables the limit. Ignored in Trusted "
                       "Mode. Default 256."),
        ),
        catalog_summary="Run inline Python against workflow variables",
        danger=True,
        notes="Has no output variable: code reads and writes the 'variables' "
              "dictionary, and successful changes are copied back to the "
              "run. Isolated mode starts from a JSON snapshot, preloads a "
              "small standard-library set, and removes parent variables that "
              "the code deletes. A timeout, crash, or returned error leaves the "
              "parent variables unchanged, while Trusted Mode writes directly "
              "and has no timeout or memory limit. Printed stdout and stderr "
              "are kept only in error details, not saved as variables. Treat "
              "both modes as arbitrary code execution: Trusted Mode can "
              "control the app and browser and is not a sandbox.",
    )

import datetime
import glob
import hashlib
import json
import os
import pathlib
import random
import re
import shutil
import subprocess
import sys
import threading
import time

from webstudio.actions.runtime.errors import ControlFlow
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.process import communicate_interruptibly
from webstudio.actions.runtime.python_safety import needs_trusted
from webstudio.secrets import redact_text


_BOOTSTRAP = r'''
import contextlib
import io
import json
import os
import sys
import traceback


def _result(payload):
    try:
        text = json.dumps(payload, ensure_ascii=False, default=str)
    except Exception as exc:
        fallback = {
            "variables": {},
            "stdout": "",
            "stderr": "",
            "error": {
                "type": "SerializationError",
                "message": str(exc),
                "traceback": "",
            },
        }
        text = json.dumps(fallback, ensure_ascii=False, default=str)
    result_file = os.environ.get("WEBSTUDIO_RESULT_FILE", "")
    if result_file:
        with open(result_file, "w", encoding="utf-8") as output:
            output.write(text)
        return
    handle = int(os.environ.get("WEBSTUDIO_RESULT_FD", "0") or 0)
    if handle <= 0:
        return
    with os.fdopen(handle, "w", encoding="utf-8") as output:
        output.write(text)


payload = json.load(sys.stdin)
variables = payload.get("variables")
if not isinstance(variables, dict):
    variables = {}

import datetime
import glob
import hashlib
import pathlib
import random
import re
import shutil
import time

limit = int(payload.get("memory_limit_mb") or 0)
if limit > 0:
    try:
        import resource
        resource.setrlimit(
            resource.RLIMIT_AS, (limit * 1024 * 1024,) * 2)
    except Exception:
        pass

scope = {
    "__builtins__": __builtins__,
    "__name__": "__webstudio_action__",
    "variables": variables,
    "os": os,
    "sys": sys,
    "re": re,
    "json": json,
    "time": time,
    "datetime": datetime,
    "random": random,
    "hashlib": hashlib,
    "pathlib": pathlib,
    "glob": glob,
    "shutil": shutil,
}
stdout = io.StringIO()
stderr = io.StringIO()
error = None
try:
    with contextlib.redirect_stdout(stdout), \
            contextlib.redirect_stderr(stderr):
        exec(compile(
            str(payload.get("code") or ""),
            "<Run_Python_Code>", "exec"), scope, scope)
except BaseException as exc:
    error = {
        "type": type(exc).__name__,
        "message": str(exc),
        "traceback": traceback.format_exc(limit=20),
    }

_result({
    "variables": scope.get("variables", variables),
    "stdout": stdout.getvalue(),
    "stderr": stderr.getvalue(),
    "error": error,
})
'''


def _truthy(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return bool(value)


def _number(value, default):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _text(value, limit=10000):
    text = redact_text(str(value or ""))
    return text if len(text) <= limit else text[:limit - 3] + "..."


def _json_state(variables):
    result = {}
    for key, value in variables.items():
        try:
            result[key] = json.dumps(
                value, ensure_ascii=False, sort_keys=True, default=str)
        except (TypeError, ValueError):
            result[key] = None
    return result


def _read_result(stream, holder):
    try:
        holder["text"] = stream.read()
    except Exception as exc:
        holder["error"] = exc
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _run_isolated(ctx, code, variables, timeout, memory_limit):
    # ctx.runtime_vars may be a run-metadata view or a subflow scope, not a
    # plain dict.  JSON needs a real snapshot; writes still go through the
    # original scope below.
    base_keys = {key for key in variables}
    meta = dict(getattr(variables, "meta", {}) or {})
    snapshot = {key: variables[key] for key in variables}
    snapshot.update(meta)
    from webstudio.platform.process import IS_WINDOWS, popen_kwargs

    holder = {}
    reader = None
    result_file = ""
    write_fd = None
    environment = os.environ.copy()
    if IS_WINDOWS:
        # Windows has no pass_fds: the child writes its result to a temporary
        # file whose path is passed through the environment.
        import tempfile
        handle, result_file = tempfile.mkstemp(
            prefix="webstudio-result-", suffix=".json")
        os.close(handle)
        environment["WEBSTUDIO_RESULT_FILE"] = result_file
    else:
        read_fd, write_fd = os.pipe()
        reader = threading.Thread(
            target=_read_result,
            args=(os.fdopen(read_fd, "r", encoding="utf-8"), holder),
            daemon=True)
        reader.start()
        environment["WEBSTUDIO_RESULT_FD"] = str(write_fd)
    payload = json.dumps({
        "code": code,
        "variables": snapshot,
        "memory_limit_mb": memory_limit,
    }, ensure_ascii=False, default=str)
    options = popen_kwargs(start_new_session=True,
                           pass_fds=(write_fd,) if write_fd else ())
    try:
        proc = subprocess.Popen(
            [sys.executable or "python3", "-I", "-c", _BOOTSTRAP],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=environment,
            **options,
        )
    except OSError as exc:
        if write_fd is not None:
            os.close(write_fd)
        if result_file:
            try:
                os.remove(result_file)
            except OSError:
                pass
        if reader is not None:
            reader.join(timeout=1)
        raise ActionError(
            f"The Python process could not start: {exc}",
            code="python_start_failed") from exc
    finally:
        if write_fd is not None:
            try:
                os.close(write_fd)
            except OSError:
                pass

    ctx.pw.active_process = proc
    try:
        stdout, stderr, stopped, timed_out = communicate_interruptibly(
            proc,
            stop_check=lambda: getattr(ctx.pw, "stop_requested", False),
            timeout=timeout,
            stdin_text=payload,
        )
    finally:
        if getattr(ctx.pw, "active_process", None) is proc:
            ctx.pw.active_process = None
    if reader is not None:
        reader.join(timeout=2)
    if result_file:
        try:
            with open(result_file, "r", encoding="utf-8") as handle:
                holder["text"] = handle.read()
        except OSError:
            pass
        finally:
            try:
                os.remove(result_file)
            except OSError:
                pass
    if stopped:
        return ControlFlow.STOP
    if timed_out:
        raise ActionError(
            f"The Python code exceeded its {timeout:g}-second timeout.",
            code="python_timeout",
            details={
                "timeout": timeout,
                "stdout": _text(stdout),
                "stderr": _text(stderr),
            },
        )

    result = {}
    text = holder.get("text") or ""
    if text:
        try:
            result = json.loads(text)
        except ValueError:
            result = {}
    if not isinstance(result, dict):
        result = {}

    error = result.get("error")
    child_stdout = result.get("stdout") or stdout or ""
    child_stderr = result.get("stderr") or stderr or ""
    if isinstance(error, dict):
        message = str(error.get("message") or "Python code failed.")
        raise ActionError(
            f"{error.get('type') or 'Exception'}: {message}",
            code="python_error",
            details={
                "traceback": _text(error.get("traceback")),
                "stdout": _text(child_stdout),
                "stderr": _text(child_stderr),
            },
        )
    if proc.returncode != 0:
        raise ActionError(
            f"The Python process exited with code {proc.returncode}.",
            code="python_exit",
            details={
                "exit_code": proc.returncode,
                "stdout": _text(child_stdout),
                "stderr": _text(child_stderr),
            },
        )
    if not result:
        raise ActionError(
            "The Python process did not return a result.",
            code="python_no_result",
            details={
                "exit_code": proc.returncode,
                "stdout": _text(child_stdout),
                "stderr": _text(child_stderr),
            },
        )

    before = _json_state(snapshot)
    updated = result.get("variables")
    if isinstance(updated, dict):
        after = _json_state(updated)
        for key, value in updated.items():
            if key in meta and key not in base_keys:
                # @run_id and @attempt are read-only run metadata.
                continue
            if before.get(key) != after.get(key):
                variables[key] = value
        for key in base_keys - set(updated):
            variables.pop(key, None)
    ctx.notify()
    return None


def _run_trusted(ctx, code):
    scope = {
        "__builtins__": __builtins__,
        "variables": ctx.runtime_vars,
        "driver": ctx.driver,
        "os": os,
        "sys": sys,
        "re": re,
        "json": json,
        "time": time,
        "datetime": datetime,
        "random": random,
        "hashlib": hashlib,
        "pathlib": pathlib,
        "glob": glob,
        "shutil": shutil,
    }
    exec(code, scope)
    ctx.notify()


def run(ctx):
    action = ctx.action
    code = str(action.get("code") or "")
    trusted = _truthy(ctx.res(action.get("trusted", False)))
    if trusted:
        _run_trusted(ctx, code)
        return None
    if needs_trusted(code):
        raise ActionError(
            "This Python code uses 'driver', which is only available when "
            "Trusted Mode is enabled.",
            code="python_trusted_required",
            details={"setting": "trusted"},
        )
    timeout = _number(ctx.res(action.get("timeout", 30.0)), 30.0)
    timeout = timeout if timeout > 0 else None
    memory_limit = int(_number(
        ctx.res(action.get("memory_limit_mb", 256)), 256))
    memory_limit = max(0, memory_limit)
    return _run_isolated(
        ctx, code, ctx.runtime_vars, timeout, memory_limit)


ACTION = action(SPEC, run=run)
