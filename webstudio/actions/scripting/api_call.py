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
        "API_Call", "Web & Databases",
        "Send an HTTP request and save the decoded response body to a "
        "variable. Handles headers, JSON or form bodies, multipart uploads, "
        "Bearer or Basic auth, redirects, downloads, and optional status, "
        "header, cookie, and full-response outputs; non-2xx responses fail "
        "with a structured error.",
        (
            Param("method", "HTTP Method", ParamType.SELECT,
                  options=HTTP_METHODS, default="GET",
                  help="HTTP verb sent with the request. GET, HEAD, and "
                       "OPTIONS do not send Request Body; POST, PUT, PATCH, "
                       "and DELETE do. POST, PUT, PATCH, and DELETE also "
                       "receive an automatic Idempotency-Key unless one is "
                       "set."),
            Param("url", "Request URL", ParamType.TEXT,
                  placeholder="https://api.example.com/items",
                  help="Full http or https URL, for example "
                       "https://api.example.com/items?limit=10. The whole "
                       "setting may be an @variable that holds the URL. "
                       "Required."),
            Param("headers", "Headers", ParamType.MULTILINE, required=False,
                  placeholder="Content-Type: application/json",
                  help="One 'Key: Value' header per line, a comma-separated "
                       "list, or a JSON object. Content-Type is inferred from "
                       "the body when omitted, and an existing Authorization "
                       "header disables the Authentication setting. The whole "
                       "setting may be an @variable holding the text or "
                       "object."),
            Param("body", "Request Body", ParamType.MULTILINE, required=False,
                  placeholder='@payload  |  {"status": "paid"}',
                  help="Request body text or an @variable. JSON-looking text "
                       "or an object/array sets Content-Type to "
                       "application/json, text containing '=' sets "
                       "application/x-www-form-urlencoded, and other text "
                       "sets text/plain. Ignored for GET, HEAD, and OPTIONS; "
                       "Multipart Files replaces it when set."),
            Param("timeout", "Timeout (seconds)", ParamType.NUMBER,
                  required=False, default=30, advanced=True, placeholder="30",
                  help="Seconds to wait for the connection and response; "
                       "empty or 0 falls back to 30. A timeout fails the "
                       "action and is marked retryable."),
            Param("response_format", "Response Format", ParamType.SELECT,
                  options=RESPONSE_FORMATS, default="Auto",
                  help="Auto parses JSON and falls back to text; Text always "
                       "decodes text; JSON requires valid JSON and fails "
                       "otherwise; Base64 returns the raw bytes encoded as a "
                       "Base64 string. Ignored when Download To is set, "
                       "because the raw bytes are written to the file."),
            Param("download_to", "Download To", ParamType.PATH,
                  required=False, default="", placeholder="downloads/report.pdf",
                  help="Run file path that receives the raw response bytes; "
                       "the path is saved into the response variable instead "
                       "of the body. Empty saves the decoded body. Use a "
                       "binary-safe path for images or archives, then "
                       "Save_to_Disk to export it."),
            Param("auth_type", "Authentication", ParamType.SELECT,
                  options=AUTH_TYPES, default="None", advanced=True,
                  help="None sends no generated Authorization header. Bearer "
                       "Token adds 'Authorization: Bearer <token>'. Basic Auth "
                       "adds an Authorization header built from Username and "
                       "Password. A manually set Authorization header wins "
                       "over this setting."),
            Param("token", "Bearer Token", ParamType.TEXT,
                  required=False, default="", advanced=True,
                  placeholder="@api_token",
                  visible_when=(("auth_type", ("Bearer Token",)),),
                  help="Bearer token text, or an @variable that holds it. "
                       "Used only when Authentication is Bearer Token and no "
                       "Authorization header is set."),
            Param("username", "Username", ParamType.TEXT,
                  required=False, default="", advanced=True,
                  placeholder="api-user",
                  visible_when=(("auth_type", ("Basic Auth",)),),
                  help="Username for Basic Auth, or an @variable that holds "
                       "it. Used only when Authentication is Basic Auth."),
            Param("password", "Password", ParamType.TEXT,
                  required=False, default="", advanced=True,
                  placeholder="@api_password",
                  visible_when=(("auth_type", ("Basic Auth",)),),
                  help="Password for Basic Auth, or an @variable that holds "
                       "it. Used only when Authentication is Basic Auth."),
            Param("follow_redirects", "Follow Redirects", ParamType.BOOLEAN,
                  required=False, default=True, advanced=True,
                  help="True follows HTTP redirects to the final URL. False "
                       "stops at the redirect and reports it as an HTTP "
                       "error, which is useful when a redirect should not be "
                       "followed."),
            Param("files", "Multipart Files", ParamType.MULTILINE,
                  required=False, default="",
                  placeholder="upload=@file_variable",
                  help="One 'field=@variable' or 'field: @variable' per line. "
                       "The variable must hold a file path in the run or home "
                       "filesystem; files are read as bytes and sent as "
                       "multipart/form-data with a generated boundary. When "
                       "set, this replaces Request Body."),
            Param("idempotency_key", "Idempotency Key", ParamType.TEXT,
                  required=False,
                  placeholder="Leave empty to use run_id + action id",
                  help="Value sent as Idempotency-Key when set. Leave empty "
                       "to use run id plus action id for POST, PUT, PATCH, and "
                       "DELETE; that value stays the same across retries. A "
                       "manually set Idempotency-Key header wins. The "
                       "automatic value is not added for GET, HEAD, or "
                       "OPTIONS, but a value entered here is sent for any "
                       "method."),
            save_to("Save response into variable name",
                     accepts=(str, dict, list), default="api_response"),
            Param("save_response_to", "Save Full Response (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True,
                  help="Optional variable name, without @, that receives a "
                       "dictionary with status, url, headers, cookies, body, "
                       "and elapsed. Leave empty to skip it."),
            Param("save_status_to", "Save Status (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True,
                  help="Optional variable name, without @, that receives the "
                       "integer HTTP status code. Leave empty to skip it."),
            Param("save_headers_to", "Save Headers (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True,
                  help="Optional variable name, without @, that receives "
                       "response headers as a dictionary. Leave empty to skip "
                       "it."),
            Param("save_cookies_to", "Save Cookies (optional)",
                  ParamType.VARIABLE, required=False, default="",
                  ref_prefix="@", advanced=True,
                  help="Optional variable name, without @, that receives "
                       "cookies from Set-Cookie as a name-to-value dictionary. "
                       "Leave empty to skip it."),
        ),
        catalog_summary="Send an HTTP request and save the response",
        notes="Writes the body to 'api_response' by default; set the optional "
              "variables to keep the status code, headers, cookies, or a "
              "dictionary with status, final URL, headers, cookies, body, and "
              "elapsed seconds. POST, PUT, PATCH, and DELETE get a stable "
              "Idempotency-Key of run id plus action id unless one is "
              "supplied, which helps a retry avoid duplicate server work, but "
              "the server must honor it. The request runs with the app's "
              "network access and sends auth tokens and bodies to the target "
              "host, so use https for credentials. Prefer Download To for "
              "binary responses, since Auto and Text decoding are meant for "
              "text or JSON.",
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

    try:
        timeout = float(resolve_val(
            action.get("timeout", 30), ctx.runtime_vars, ctx.pw) or 30)
    except (TypeError, ValueError):
        timeout = 30.0
    if timeout <= 0:
        timeout = 30.0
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
