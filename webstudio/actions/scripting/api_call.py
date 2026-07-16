# -*- coding: utf-8 -*-
"""The API_Call action: its catalog entry and settings."""

import base64
import json
import os
import re
import time
import urllib.error
import urllib.request
import uuid

from webstudio.actions.constants import HTTP_METHODS
from webstudio.actions.registry import action
from webstudio.actions.runtime.execution.errors import ActionError
from webstudio.actions.runtime.process import run_interruptibly
from webstudio.actions.runtime.values import resolve_path, resolve_val
from webstudio.actions.spec import ActionSpec, Param, ParamType, save_to

AUTH_TYPES = ("None", "Bearer Token", "Basic Auth")
RESPONSE_FORMATS = ("Auto", "Text", "JSON", "Base64")

SPEC = ActionSpec(
        "API_Call", "Scripting & Automation",
        "Send HTTP/REST request and save the response",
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
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default=30, advanced=True),
            Param("response_format", "Response Format", ParamType.SELECT,
                  options=RESPONSE_FORMATS, default="Auto",
                  help="Auto parses JSON and falls back to text."),
            Param("download_to", "Download To", ParamType.PATH,
                  required=False, default="",
                  help="Save the raw response into a run file instead of a "
                       "variable. The path is saved into the variable below."),
            Param("auth_type", "Authentication", ParamType.SELECT,
                  options=AUTH_TYPES, default="None", advanced=True),
            Param("token", "Bearer Token", ParamType.TEXT,
                  required=False, default="", advanced=True,
                  visible_when=(("auth_type", ("Bearer Token",)),)),
            Param("username", "Username", ParamType.TEXT,
                  required=False, default="", advanced=True,
                  visible_when=(("auth_type", ("Basic Auth",)),)),
            Param("password", "Password", ParamType.TEXT,
                  required=False, default="", advanced=True,
                  visible_when=(("auth_type", ("Basic Auth",)),)),
            Param("follow_redirects", "Follow Redirects", ParamType.BOOLEAN,
                  required=False, default=True, advanced=True),
            Param("files", "Multipart Files", ParamType.MULTILINE,
                  required=False, default="",
                  placeholder="upload=@file_variable",
                  help="One field=@variable per line. Variables name run "
                       "files."),
            Param("idempotency_key", "Idempotency Key", ParamType.TEXT,
                  required=False,
                  placeholder="Leave empty to use run_id + action id",
                  help="Sent as Idempotency-Key for POST, PUT, PATCH and "
                       "DELETE. The default stays the same across retries."),
            save_to("Save response into variable name",
                     accepts=(str, dict, list), default="api_response"),
            Param("save_response_to", "Save Full Response (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True),
            Param("save_status_to", "Save Status (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True),
            Param("save_headers_to", "Save Headers (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True),
            Param("save_cookies_to", "Save Cookies (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True),
        ),
    )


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


def _multipart(ctx, raw, headers):
    """Build a multipart body from ``field=@variable`` lines."""
    entries = []
    for line in str(raw or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if "=" in line:
            field, value = line.split("=", 1)
        elif ":" in line:
            field, value = line.split(":", 1)
        else:
            raise ValueError(
                f"Multipart line '{line}' needs field=@variable.")
        field = field.strip()
        value = value.strip()
        if not field or not value:
            raise ValueError(
                f"Multipart line '{line}' needs a field and a variable.")
        resolved = resolve_val(value, ctx.runtime_vars, ctx.pw, strict=True)
        if not isinstance(resolved, str):
            raise TypeError(
                f"Multipart field '{field}' is not a file path.")
        path = ctx.vfs.source(ctx.vfs.runtime_read_path(resolved))
        if not os.path.isfile(path):
            raise FileNotFoundError(
                f"Multipart field '{field}' is not a file: {resolved}")
        with open(path, "rb") as handle:
            entries.append((field, os.path.basename(path), handle.read()))
    if not entries:
        return None

    boundary = f"----WebStudio{uuid.uuid4().hex}"
    chunks = []
    for field, filename, data in entries:
        chunks.append(
            f"--{boundary}\r\n"
            f'Content-Disposition: form-data; name="{field}"; '
            f'filename="{filename}"\r\n'
            "Content-Type: application/octet-stream\r\n\r\n"
            .encode("utf-8"))
        chunks.append(data)
        chunks.append(b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode("utf-8"))
    headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
    return b"".join(chunks)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _apply_auth(ctx, headers):
    auth_type = str(ctx.action.get("auth_type") or "None")
    if any(key.lower() == "authorization" for key in headers):
        return
    if auth_type == "Bearer Token":
        token = resolve_val(
            ctx.action.get("token", ""), ctx.runtime_vars, ctx.pw)
        if token:
            headers["Authorization"] = f"Bearer {token}"
    elif auth_type == "Basic Auth":
        username = resolve_val(
            ctx.action.get("username", ""), ctx.runtime_vars, ctx.pw)
        password = resolve_val(
            ctx.action.get("password", ""), ctx.runtime_vars, ctx.pw)
        raw = f"{username}:{password}".encode("utf-8")
        headers["Authorization"] = (
            "Basic " + base64.b64encode(raw).decode("ascii"))


def _cookies(headers):
    found = {}
    if hasattr(headers, "items") and not isinstance(headers, (list, tuple)):
        values = [value for key, value in headers.items()
                  if str(key).lower() == "set-cookie"]
    else:
        values = list(headers or [])
    for value in values:
        first = str(value).split(";", 1)[0]
        if "=" in first:
            name, cookie = first.split("=", 1)
            found[name.strip()] = cookie.strip()
    return found


def _decode(data, content_type, response_format):
    charset = "utf-8"
    match = re.search(r"charset=([\w.-]+)", content_type or "", re.I)
    if match:
        charset = match.group(1)
    if response_format == "Base64":
        return base64.b64encode(data).decode("ascii")
    text = data.decode(charset, "replace")
    if response_format == "Text":
        return text
    if response_format == "JSON":
        try:
            return json.loads(text)
        except ValueError as exc:
            raise ValueError(f"The API response is not valid JSON: {exc}") \
                from exc
    try:
        return json.loads(text)
    except ValueError:
        return text


def run(ctx):
    action = ctx.action
    method = str(action.get("method", "GET")).upper()
    url = str(resolve_val(action.get("url", ""), ctx.runtime_vars, ctx.pw))
    destination = ctx.dest("save_to", "api_response")
    headers = _parse_headers(
        resolve_val(action.get("headers", ""), ctx.runtime_vars, ctx.pw))
    _apply_auth(ctx, headers)
    body_raw = resolve_val(
        action.get("body", ""), ctx.runtime_vars, ctx.pw)
    files = resolve_val(
        action.get("files", ""), ctx.runtime_vars, ctx.pw)
    if files and str(files).strip():
        body = _multipart(ctx, files, headers)
    else:
        body = None
        if method in ("POST", "PUT", "DELETE", "PATCH"):
            body = _build_body(body_raw, headers)
    if not any(key.lower() == "user-agent" for key in headers):
        headers["User-Agent"] = "WebStudio/1.0"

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

    timeout = float(resolve_val(
        action.get("timeout", 30), ctx.runtime_vars, ctx.pw) or 30)
    follow = str(action.get("follow_redirects", "true")).strip().lower() \
        not in ("false", "0", "no", "off")
    request = urllib.request.Request(
        url, data=body, headers=headers, method=method)

    def fetch():
        started = time.monotonic()
        opener = None
        if not follow:
            opener = urllib.request.build_opener(_NoRedirect())
        try:
            raw_response = (
                opener.open(request, timeout=timeout) if opener is not None
                else urllib.request.urlopen(request, timeout=timeout))
            with raw_response as response:
                data = response.read()
                response_headers = dict(response.headers.items())
                response_cookies = _cookies(
                    response.headers.get_all("Set-Cookie")
                    if hasattr(response.headers, "get_all")
                    else response_headers)
                status = int(getattr(response, "status", 200))
                final_url = getattr(response, "url", url)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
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
        return {
            "data": data,
            "headers": response_headers,
            "cookies": response_cookies,
            "status": status,
            "url": final_url,
            "elapsed": max(0.0, time.monotonic() - started),
        }

    response = run_interruptibly(ctx.pw, fetch)
    if getattr(ctx.pw, "stop_requested", False):
        raise RuntimeError("Stopped by user.")

    content_type = ""
    for key_name, value in response["headers"].items():
        if str(key_name).lower() == "content-type":
            content_type = str(value)
            break
    cookies = response["cookies"]
    download_to = resolve_path(
        action.get("download_to", ""), ctx.runtime_vars, ctx.pw)
    if str(download_to or "").strip():
        path = ctx.vfs.runtime_path(download_to)
        ctx.vfs.write_bytes(path, response["data"])
        ctx.runtime_vars[destination] = path
        body_value = ""
    else:
        body_value = _decode(
            response["data"], content_type, action.get("response_format"))
        ctx.runtime_vars[destination] = body_value

    full = {
        "status": response["status"],
        "url": response["url"],
        "headers": response["headers"],
        "cookies": cookies,
        "body": body_value,
        "elapsed": response["elapsed"],
    }
    for key_name, value in (
            ("save_status_to", response["status"]),
            ("save_headers_to", response["headers"]),
            ("save_cookies_to", cookies),
            ("save_response_to", full)):
        target = ctx.dest(key_name, "")
        if target:
            ctx.runtime_vars[target] = ctx.detach(value)
    return destination


ACTION = action(SPEC, run=run)
