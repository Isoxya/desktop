# -*- coding: utf-8 -*-
"""The API_Call action: its catalog entry and settings."""

from webstudio.actions.spec import (
    ActionSpec, Param, ParamType, save_to,
)
from webstudio.actions.constants import (
    HTTP_METHODS,
)
from webstudio.actions.registry import action

SPEC = ActionSpec(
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
            Param("idempotency_key", "Idempotency Key", ParamType.TEXT,
                  required=False,
                  placeholder="Leave empty to use run_id + action id",
                  help="Sent as Idempotency-Key for POST, PUT, PATCH and "
                       "DELETE. The default stays the same across retries, "
                       "so a server that supports the header can ignore "
                       "duplicate requests."),
            save_to("Save response into variable name",
                     accepts=(str, dict, list), default="api_response"),
        ),
    )

import json
import re
import urllib.error
import urllib.request

from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.logging import log_verbose
from webstudio.actions.runtime.process import run_interruptibly
from webstudio.actions.runtime.values import resolve_val

def _parse_headers(raw):
    if isinstance(raw, dict):
        return {str(key): str(value) for key, value in raw.items()}
    text = str(raw or "").strip()
    if not text:
        return {}
    if text.startswith("{"):
        try:
            return {str(key): str(value)
                    for key, value in json.loads(text).items()}
        except (json.JSONDecodeError, AttributeError):
            pass
    headers = {}
    for part in re.split(r"\n|,\s*(?=[\w-]+\s*:)", text):
        if ":" in part:
            key, value = part.split(":", 1)
            headers[key.strip()] = value.strip()
    return headers


def _build_body(raw, headers):
    if raw is None or raw == "":
        return None
    if isinstance(raw, (dict, list)):
        data, content_type = json.dumps(raw), "application/json"
    else:
        data = str(raw)
        stripped = data.strip()
        if stripped and stripped[0] in "{[":
            content_type = "application/json"
        elif "=" in stripped:
            content_type = "application/x-www-form-urlencoded"
        else:
            content_type = "text/plain"
    if not any(key.lower() == "content-type" for key in headers):
        headers["Content-Type"] = content_type
    return data.encode("utf-8")


def run(ctx):
    action = ctx.action
    method = str(action.get("method", "GET")).upper()
    url = str(resolve_val(action.get("url", ""), ctx.runtime_vars, ctx.pw))
    destination = ctx.dest("save_to", "api_response")
    headers = _parse_headers(
        resolve_val(action.get("headers", ""), ctx.runtime_vars, ctx.pw))
    body_raw = resolve_val(
        action.get("body", ""), ctx.runtime_vars, ctx.pw)
    body = None
    if method in ("POST", "PUT", "DELETE", "PATCH"):
        body = _build_body(body_raw, headers)
    elif body_raw not in (None, ""):
        log_verbose(ctx.pw,
                    f"[VERBOSE] Request body ignored for {method} request.")
    if not any(key.lower() == "user-agent" for key in headers):
        headers["User-Agent"] = "WebStudio/1.0"

    # Retries must reuse the same key so a server can deduplicate the request.
    # ``run_id`` and the action identity stay fixed across attempts.
    key = str(resolve_val(
        action.get("idempotency_key", ""), ctx.runtime_vars, ctx.pw) or "")
    key = key.strip()
    if not key and method not in ("GET", "HEAD", "OPTIONS"):
        run_id = str(getattr(ctx.flow, "run_id", "") or "")
        action_id = str(action.get("id") or "") or str(ctx.index)
        key = ":".join(part for part in (run_id, action_id) if part)
    if key and not any(
            name.lower() == "idempotency-key" for name in headers):
        headers["Idempotency-Key"] = key

    log_verbose(
        ctx.pw,
        f"[VERBOSE] API Call [{method}] {url} | headers={headers} | "
        f"body={'yes' if body else 'no'}")
    request = urllib.request.Request(
        url, data=body, headers=headers, method=method)

    def fetch():
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read().decode(charset, "replace")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            # 408 (timeout) and 429 (rate limit) are transient by definition;
            # 5xx responses may be temporary server trouble.  Everything else
            # (notably 4xx client errors) needs a changed request.
            retryable = (
                exc.code in (408, 429) or 500 <= exc.code < 600)
            raise ActionError(
                f"HTTP {exc.code} {exc.reason} from {url}: {detail}",
                code="http_status",
                details={"status": exc.code, "url": url},
                retryable=retryable,
                cause=exc,
            ) from exc
        except urllib.error.URLError as exc:
            raise ActionError(
                f"Request to {url} failed: {exc.reason}",
                code="connection_error",
                details={"url": url},
                retryable=True,
                cause=exc,
            ) from exc
        except TimeoutError as exc:
            raise ActionError(
                f"Request to {url} timed out.",
                code="timeout",
                details={"url": url},
                retryable=True,
                cause=exc,
            ) from exc

    response_body = run_interruptibly(ctx.pw, fetch)
    if getattr(ctx.pw, "stop_requested", False):
        raise RuntimeError("Stopped by user.")
    try:
        ctx.runtime_vars[destination] = json.loads(response_body)
    except json.JSONDecodeError:
        ctx.runtime_vars[destination] = response_body
    return destination

ACTION = action(SPEC, run=run)
