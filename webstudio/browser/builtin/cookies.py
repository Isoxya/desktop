# -*- coding: utf-8 -*-
"""Cookie management through WebKit's CookieManager.

The manager is the authoritative store: it sees HttpOnly and Secure cookies
as well as ordinary JavaScript-visible ones.  The old ``document.cookie``
fallback is kept only for builds that expose no NetworkSession/CookieManager;
it cannot observe HttpOnly cookies and cannot reliably delete them.
"""

import json
import time
import urllib.parse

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


def _same_site_name(value):
    if value is None:
        return None
    nick = getattr(value, "value_nick", None)
    if not nick:
        text = str(value)
        nick = text.rsplit(".", 1)[-1]
    nick = str(nick).replace("_", "").lower()
    return {"lax": "Lax", "strict": "Strict", "none": "None"}.get(nick)


def _cookie_to_dict(cookie):
    """Map a Soup.Cookie (or similar) onto the WebDriver cookie shape."""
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
    secure = _obj_get(cookie, "get_secure", "is_secure")
    if secure is not None:
        out["secure"] = bool(secure)
    http_only = _obj_get(cookie, "get_http_only", "is_http_only",
                         "get_is_http_only")
    if http_only is not None:
        out["httpOnly"] = bool(http_only)
    same_site = _same_site_name(
        _obj_get(cookie, "get_same_site_policy", "get_same_site"))
    if same_site:
        out["sameSite"] = same_site
    expiry = _obj_get(cookie, "get_expires", "get_expiry_date",
                      "get_expiration_date")
    if expiry is not None:
        if hasattr(expiry, "to_unix"):
            try:
                expiry = expiry.to_unix()
            except Exception:
                expiry = None
        if isinstance(expiry, (int, float)) and expiry > 0:
            out["expiry"] = int(expiry)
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

    def _manager_cookies(self, manager, uri, timeout=10.0):
        """Read cookies for ``uri`` or all cookies, synchronously in a job."""
        state = {}

        def _callback(source, result, data=None):
            try:
                if uri:
                    state["value"] = manager.get_cookies_finish(result)
                else:
                    state["value"] = manager.get_all_cookies_finish(result)
            except Exception as exc:
                state["error"] = exc

        try:
            if uri:
                manager.get_cookies(uri, None, _callback, None)
            else:
                manager.get_all_cookies(None, _callback, None)
            self._pump(state, ("value", "error"), timeout, "read cookies")
        except Exception as exc:
            raise WebDriverException("Could not read browser cookies: %s" % exc)
        if "error" in state:
            raise WebDriverException(
                "Could not read browser cookies: %s" % state["error"])
        return [_cookie_to_dict(item) for item in _iter_model(state.get("value"))]

    def _manager_cookie_call(self, manager, label, method, *args):
        """Run one async CookieManager mutation and wait for it to finish."""
        state = {}

        def _callback(source, result, data=None):
            try:
                finish = getattr(manager, method + "_finish", None)
                state["value"] = finish(result) if callable(finish) else True
            except Exception as exc:
                state["error"] = exc

        try:
            getattr(manager, method)(*args, None, _callback, None)
            self._pump(state, ("value", "error"), 10.0, label)
        except Exception as exc:
            raise WebDriverException(
                "Could not %s: %s" % (label, getattr(exc, "message", exc)))
        if "error" in state:
            raise WebDriverException(
                "Could not %s: %s" % (label, state["error"]))
        if state.get("value") is False:
            raise WebDriverException("The browser refused to %s." % label)
        return True

    @staticmethod
    def _cookie_matches_host(cookie, host):
        domain = str(cookie.get("domain") or "").lstrip(".").lower()
        host = str(host or "").lower()
        if not domain or not host:
            return False
        return host == domain or host.endswith("." + domain)

    def _cookies_from_manager(self, view, uri):
        manager = self._cookie_manager(view)
        if manager is None or not hasattr(manager, "get_cookies") \
                or not hasattr(manager, "get_cookies_finish"):
            return None
        try:
            cookies = [c for c in self._manager_cookies(manager, uri)
                       if c.get("name")]
            # get_cookies(uri) omits Secure cookies on an HTTP page.  The
            # manager still stores them, so merge the session's all-cookie
            # list for this host.  That also preserves HttpOnly cookies.
            host = urllib.parse.urlparse(uri).hostname or ""
            if host:
                known = {(c.get("name"), c.get("domain"), c.get("path"))
                         for c in cookies}
                for item in self._manager_cookies(manager, ""):
                    key = (item.get("name"), item.get("domain"),
                           item.get("path"))
                    if key in known:
                        continue
                    if self._cookie_matches_host(item, host):
                        cookies.append(item)
                        known.add(key)
            return cookies
        except Exception:
            return None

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

    def _soup_cookie(self, cookie, view):
        """Build the Soup.Cookie object expected by WebKit.CookieManager."""
        from gi.repository import Soup

        uri = view.get_uri() or ""
        host = urllib.parse.urlparse(uri).hostname or ""
        name = str(cookie.get("name") or "").strip()
        value = cookie.get("value")
        domain = str(cookie.get("domain") or host).strip()
        path = str(cookie.get("path") or "/").strip() or "/"
        if not domain:
            raise WebDriverException(
                "Unable to set cookie %r: the page has no host name." % name)
        max_age = -1
        expiry = cookie.get("expiry")
        if expiry is not None:
            try:
                max_age = max(0, int(float(expiry)) - int(time.time()))
            except (TypeError, ValueError):
                max_age = -1
        result = Soup.Cookie.new(
            name, "" if value is None else str(value), domain, path, max_age)
        result.set_secure(bool(cookie.get("secure")))
        result.set_http_only(bool(cookie.get("httpOnly")))
        same_site = str(cookie.get("sameSite") or "").strip().lower()
        policy = {
            "lax": Soup.SameSitePolicy.LAX,
            "strict": Soup.SameSitePolicy.STRICT,
            "none": Soup.SameSitePolicy.NONE,
        }.get(same_site)
        if policy is not None:
            result.set_same_site_policy(policy)
        return result

    def add_cookie(self, cookie):
        if not isinstance(cookie, dict):
            raise WebDriverException("Cookie must be a dictionary, got %r." % (cookie,))
        name = str(cookie.get("name") or "").strip()
        if not name:
            raise WebDriverException("Cookie must have a 'name'.")
        value = cookie.get("value")

        def job():
            _handle, view = self._resolve_current_main()
            uri = view.get_uri() or ""
            if not uri or uri.startswith("about:") or uri.startswith("data:"):
                raise WebDriverException(
                    "Unable to set cookie %r: open a normal page first." % name)
            manager = self._cookie_manager(view)
            if manager is not None and hasattr(manager, "add_cookie"):
                try:
                    manager_cookie = self._soup_cookie(cookie, view)
                except Exception as exc:
                    raise WebDriverException(
                        "Unable to set cookie %r: %s" % (name, exc))
                self._manager_cookie_call(
                    manager, "set cookie %r" % name, "add_cookie",
                    manager_cookie)
                return True

            # Legacy fallback for a WebKit build without a cookie manager.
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
            body = ("document.cookie = %s;\n"
                    "var names = wsParseCookies().map(function(c) { return c.name; });\n"
                    "return {ok: names.indexOf(%s) >= 0};") % (
                        json.dumps(cookie_str), json.dumps(name))
            if not self._run_on(view, _wrap(body), None, "set cookie"):
                raise WebDriverException(
                    "The browser refused cookie %r (check the domain, Secure flag and page scheme)." % name)
            return True

        return self._submit(job, "set cookie")

    def delete_cookie(self, name):
        name = str(name)

        def job():
            _handle, view = self._resolve_current_main()
            uri = view.get_uri() or ""
            host = urllib.parse.urlparse(uri).hostname or ""
            manager = self._cookie_manager(view)
            deleted = False
            if manager is not None and hasattr(manager, "delete_cookie"):
                # Use all cookies: get_cookies(uri) hides Secure cookies on
                # an HTTP page, but those cookies still need deleting.
                cookies = self._manager_cookies(manager, "")
                for item in cookies:
                    if item.get("name") != name:
                        continue
                    if host and not self._cookie_matches_host(item, host):
                        continue
                    try:
                        raw = self._soup_cookie(item, view)
                    except Exception:
                        continue
                    self._manager_cookie_call(
                        manager, "delete cookie %r" % name,
                        "delete_cookie", raw)
                    deleted = True
                if deleted:
                    return True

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
            if manager is not None and hasattr(manager, "delete_cookie") \
                    and hasattr(manager, "get_all_cookies"):
                cookies = self._manager_cookies(manager, "")
                for item in cookies:
                    try:
                        raw = self._soup_cookie(item, view)
                    except Exception:
                        continue
                    try:
                        self._manager_cookie_call(
                            manager, "delete cookie %r" % item.get("name"),
                            "delete_cookie", raw)
                    except Exception:
                        continue
                return True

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
                print(
                    "WARNING: %d cookie(s) survived the built-in browser's "
                    "delete-all sweep." % left)
            return True

        return self._submit(job, "delete cookies")
