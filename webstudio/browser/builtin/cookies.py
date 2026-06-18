# -*- coding: utf-8 -*-
"""Cookie management through WebKit and page JavaScript."""

import json
import time

from webstudio.browser.builtin.common import WebDriverException
from webstudio.browser.builtin.script import _wrap


def _iter_model(model):
    """Best effort iteration over a GListModel / list / None."""
    if model is None:
        return []
    if isinstance(model, (list, tuple)):
        return list(model)
    get_n_items = getattr(model, "get_n_items", None)
    get_item = getattr(model, "get_item", None)
    if callable(get_n_items) and callable(get_item):
        items = []
        try:
            for i in range(int(get_n_items())):
                item = get_item(i)
                if item is not None:
                    items.append(item)
        except Exception:
            return items
        return items
    try:
        return list(model)
    except TypeError:
        return []

def _obj_get(obj, *names):
    for name in names:
        fn = getattr(obj, name, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                continue
    return None

def _cookie_to_dict(cookie):
    """Map a WebKit.Cookie (or similar) onto Selenium's cookie dictionary."""
    out = {}
    pairs = (
        ("name", ("get_name", "name")),
        ("value", ("get_value", "value")),
        ("domain", ("get_domain", "domain")),
        ("path", ("get_path", "path")),
    )
    for key, getters in pairs:
        val = _obj_get(cookie, *getters)
        if val is not None:
            out[key] = str(val)
    secure = _obj_get(cookie, "is_secure")
    if secure is not None:
        out["secure"] = bool(secure)
    http_only = _obj_get(cookie, "is_http_only", "get_is_http_only")
    if http_only is not None:
        out["httpOnly"] = bool(http_only)
    same_site = _obj_get(cookie, "get_same_site")
    if same_site is not None:
        nick = getattr(same_site, "value_nick", None) or getattr(same_site, "value_name", None)
        if isinstance(nick, str) and nick.lower() in ("lax", "strict", "none"):
            out["sameSite"] = nick.capitalize()
    expiry = _obj_get(cookie, "get_expiry_date", "get_expires", "get_expiration_date")
    if isinstance(expiry, (int, float)) and expiry > 0:
        try:
            out["expiry"] = int(expiry)
        except (TypeError, ValueError):
            pass
    return out


class BuiltinCookieMixin:
    @staticmethod
    def _cookie_manager(view):
        try:
            if hasattr(view, "get_network_session"):
                session = view.get_network_session()
                if session is not None and hasattr(session, "get_cookie_manager"):
                    manager = session.get_cookie_manager()
                    if manager is not None:
                        return manager
            if hasattr(view, "get_context"):
                context = view.get_context()
                if context is not None and hasattr(context, "get_cookie_manager"):
                    return context.get_cookie_manager()
        except Exception:
            return None
        return None

    def _cookies_from_manager(self, view, uri):
        manager = self._cookie_manager(view)
        if manager is None or not hasattr(manager, "get_cookies") \
                or not hasattr(manager, "get_cookies_finish"):
            return None
        state = {}

        def _callback(source, result, data=None):
            try:
                state["value"] = manager.get_cookies_finish(result)
            except Exception as exc:
                state["error"] = exc

        try:
            manager.get_cookies(uri, None, _callback, None)
            self._pump(state, ("value", "error"), 10.0, "read cookies")
        except Exception:
            return None
        if "value" not in state:
            return None
        cookies = [_cookie_to_dict(item) for item in _iter_model(state["value"])]
        return [c for c in cookies if c.get("name")]

    def get_cookies(self):
        def job():
            _handle, view = self._resolve_current_main()
            uri = view.get_uri() or ""
            cookies = None
            if uri and not uri.startswith("about:") and not uri.startswith("data:"):
                cookies = self._cookies_from_manager(view, uri)
            if cookies is None:
                cookies = self._run_on(view, _wrap("return {ok: wsParseCookies()};"),
                                       None, "read cookies")
            return cookies or []

        return self._submit(job, "read cookies")

    def get_cookie(self, name):
        for cookie in self.get_cookies():
            if cookie.get("name") == name:
                return cookie
        return None

    def add_cookie(self, cookie):
        if not isinstance(cookie, dict):
            raise WebDriverException("Cookie must be a dictionary, got %r." % (cookie,))
        name = str(cookie.get("name") or "").strip()
        if not name:
            raise WebDriverException("Cookie must have a 'name'.")
        value = cookie.get("value")
        parts = ["%s=%s" % (name, "" if value is None else value)]
        if cookie.get("domain"):
            parts.append("Domain=%s" % cookie["domain"])
        if cookie.get("path"):
            parts.append("Path=%s" % cookie["path"])
        if cookie.get("secure"):
            parts.append("Secure")
        if cookie.get("httpOnly"):
            parts.append("HttpOnly")
        same_site = cookie.get("sameSite")
        if same_site in ("Strict", "Lax", "None"):
            parts.append("SameSite=%s" % same_site)
        if cookie.get("expiry") is not None:
            try:
                max_age = int(float(cookie["expiry"])) - int(time.time())
                parts.append("Max-Age=%d" % max(0, max_age))
            except (TypeError, ValueError):
                pass
        cookie_str = "; ".join(parts)

        def job():
            _handle, view = self._resolve_current_main()
            uri = view.get_uri() or ""
            if not uri or uri.startswith("about:") or uri.startswith("data:"):
                raise WebDriverException(
                    "Unable to set cookie %r: open a normal page first." % name)
            body = ("document.cookie = %s;\n"
                    "var names = wsParseCookies().map(function(c) { return c.name; });\n"
                    "return {ok: names.indexOf(%s) >= 0};") % (json.dumps(cookie_str), json.dumps(name))
            if not self._run_on(view, _wrap(body), None, "set cookie"):
                raise WebDriverException(
                    "The browser refused cookie %r (check the domain, Secure flag and page scheme)." % name)
            return True

        return self._submit(job, "set cookie")

    def delete_cookie(self, name):
        name = str(name)

        def job():
            _handle, view = self._resolve_current_main()
            body = (
                "var name = %s;\n"
                "var host = location.hostname;\n"
                "var paths = ['/', location.pathname];\n"
                "var dir = location.pathname.replace(/\\/[^\\/]*$/, '');\n"
                "if (dir && paths.indexOf(dir) < 0) paths.push(dir);\n"
                "var domains = ['', '.' + host, host];\n"
                "for (var p = 0; p < paths.length; p++) {\n"
                "  for (var d = 0; d < domains.length; d++) {\n"
                "    var s = name + '=; Max-Age=0; path=' + paths[p];\n"
                "    if (domains[d]) s += '; domain=' + domains[d];\n"
                "    document.cookie = s;\n"
                "  }\n"
                "}\n"
                "var left = 0;\n"
                "wsParseCookies().forEach(function(c) { if (c.name === name) left++; });\n"
                "return {ok: left};"
            ) % json.dumps(name)
            left = self._run_on(view, _wrap(body), None, "delete cookie")
            if left:
                raise WebDriverException(
                    "Cookie %r is still present (it may be HttpOnly; use 'Delete All Cookies')." % name)
            return True

        return self._submit(job, "delete cookie")

    def delete_all_cookies(self):
        def job():
            _handle, view = self._resolve_current_main()
            manager = self._cookie_manager(view)
            if manager is not None and hasattr(manager, "delete_all_cookies"):
                state = {}

                def _callback(source, result, data=None):
                    try:
                        finish = getattr(manager, "delete_all_cookies_finish", None)
                        if callable(finish):
                            finish(result)
                    except Exception:
                        pass
                    state["done"] = True

                try:
                    manager.delete_all_cookies(None, _callback, None)
                    self._pump(state, ("done",), 10.0, "delete cookies")
                except Exception:
                    pass
            body = (
                "var names = wsParseCookies().map(function(c) { return c.name; });\n"
                "for (var i = 0; i < names.length; i++) {\n"
                "  document.cookie = names[i] + '=; Max-Age=0; path=/';\n"
                "  document.cookie = names[i] + '=; Max-Age=0; path=' + location.pathname;\n"
                "}\n"
                "return {ok: wsParseCookies().length};"
            )
            left = self._run_on(view, _wrap(body), None, "delete cookies")
            if left:
                try:
                    self.window.log_message(
                        "WARNING: %d cookie(s) survived the built-in browser's delete-all sweep." % left)
                except Exception:
                    pass
            return True

        return self._submit(job, "delete cookies")
