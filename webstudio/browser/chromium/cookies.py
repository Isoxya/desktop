# -*- coding: utf-8 -*-
"""Cookie management through the WebView2 Network CDP domain."""

import urllib.parse

from webstudio.browser.compat import WebDriverException


def _cookie_to_dict(cookie):
    cookie = cookie or {}
    result = {
        "name": str(cookie.get("name") or ""),
        "value": str(cookie.get("value") or ""),
    }
    for key in ("domain", "path"):
        value = cookie.get(key)
        if value is not None:
            result[key] = str(value)
    for key in ("secure", "httpOnly"):
        if key in cookie:
            result[key] = bool(cookie.get(key))
    same_site = cookie.get("sameSite")
    if same_site:
        result["sameSite"] = str(same_site)
    expires = cookie.get("expires")
    try:
        expires = float(expires)
    except (TypeError, ValueError):
        expires = 0
    if expires > 0:
        result["expiry"] = int(expires)
    return result


class WebView2CookieMixin:

    @staticmethod
    def _cookie_matches_host(cookie, host):
        domain = str(cookie.get("domain") or "").lstrip(".").lower()
        host = str(host or "").lower()
        if not domain or not host:
            return False
        return host == domain or host.endswith("." + domain)

    @staticmethod
    def _current_host(uri):
        try:
            return urllib.parse.urlsplit(str(uri or "")).hostname or ""
        except ValueError:
            return ""

    def _cookie_cdp(self, host):
        return self._cdp(host)

    def get_cookies(self):
        def job():
            _handle, host = self._resolve_current_main()
            uri = str(host.get_uri() or "")
            cdp = self._cookie_cdp(host)
            cookies = []
            try:
                if uri and not uri.startswith(("about:", "data:")):
                    result = cdp.call("Network.getCookies", {"urls": [uri]})
                    cookies = list(result.get("cookies") or [])
                else:
                    result = cdp.call("Network.getAllCookies")
                    cookies = list(result.get("cookies") or [])
                if uri:
                    # getCookies omits Secure cookies on an HTTP page and can
                    # omit HttpOnly cookies.  Merge the session store for the
                    # same host, exactly like the WebKit backend does.
                    host_name = self._current_host(uri)
                    if host_name:
                        all_result = cdp.call("Network.getAllCookies")
                        known = {
                            (c.get("name"), c.get("domain"), c.get("path"))
                            for c in cookies
                        }
                        for cookie in all_result.get("cookies") or []:
                            key = (
                                cookie.get("name"),
                                cookie.get("domain"),
                                cookie.get("path"),
                            )
                            if key in known:
                                continue
                            if self._cookie_matches_host(cookie, host_name):
                                cookies.append(cookie)
                                known.add(key)
            except Exception as exc:
                raise WebDriverException(
                    "Could not read WebView2 cookies: %s" % (exc,)) from exc
            return [
                _cookie_to_dict(cookie)
                for cookie in cookies
                if cookie.get("name")
            ]

        return self._submit(job, "read cookies")

    def get_cookie(self, name):
        for cookie in self.get_cookies():
            if cookie.get("name") == name:
                return cookie
        return None

    def add_cookie(self, cookie):
        if not isinstance(cookie, dict):
            raise WebDriverException(
                "Cookie must be a dictionary, got %r." % (cookie,))
        name = str(cookie.get("name") or "").strip()
        if not name:
            raise WebDriverException("Cookie must have a 'name'.")
        value = cookie.get("value")

        def job():
            _handle, host = self._resolve_current_main()
            uri = str(host.get_uri() or "")
            if not uri or uri.startswith(("about:", "data:")):
                raise WebDriverException(
                    "Unable to set cookie %r: open a normal page first." % name)
            params = {
                "name": name,
                "value": "" if value is None else str(value),
                "url": uri,
            }
            if cookie.get("domain"):
                params["domain"] = str(cookie["domain"])
            if cookie.get("path"):
                params["path"] = str(cookie["path"])
            if cookie.get("secure"):
                params["secure"] = True
            if cookie.get("httpOnly"):
                params["httpOnly"] = True
            same_site = str(cookie.get("sameSite") or "").strip().lower()
            if same_site in ("lax", "strict", "none"):
                params["sameSite"] = same_site.capitalize()
            if cookie.get("expiry") is not None:
                try:
                    params["expires"] = float(cookie["expiry"])
                except (TypeError, ValueError):
                    pass
            try:
                result = self._cookie_cdp(host).call(
                    "Network.setCookie", params)
            except Exception as exc:
                raise WebDriverException(
                    "Unable to set cookie %r: %s" % (name, exc)) from exc
            if result.get("success") is False:
                raise WebDriverException(
                    "The browser refused cookie %r (check the domain, Secure "
                    "flag and page scheme)." % name)
            return True

        return self._submit(job, "set cookie")

    def delete_cookie(self, name):
        name = str(name)

        def job():
            _handle, host = self._resolve_current_main()
            uri = str(host.get_uri() or "")
            host_name = self._current_host(uri)
            cdp = self._cookie_cdp(host)
            try:
                result = cdp.call("Network.getAllCookies")
                cookies = list(result.get("cookies") or [])
            except Exception as exc:
                raise WebDriverException(
                    "Could not read WebView2 cookies: %s" % (exc,)) from exc
            deleted = False
            for cookie in cookies:
                if cookie.get("name") != name:
                    continue
                if host_name and not self._cookie_matches_host(cookie, host_name):
                    continue
                params = {"name": name}
                if cookie.get("domain"):
                    params["domain"] = cookie["domain"]
                if cookie.get("path"):
                    params["path"] = cookie["path"]
                try:
                    cdp.call("Network.deleteCookies", params)
                    deleted = True
                except Exception:
                    continue
            return deleted

        return self._submit(job, "delete cookie")

    def delete_all_cookies(self):
        def job():
            _handle, host = self._resolve_current_main()
            try:
                self._cookie_cdp(host).call("Network.clearBrowserCookies")
            except Exception as exc:
                raise WebDriverException(
                    "Could not delete WebView2 cookies: %s" % (exc,)) from exc
            return True

        return self._submit(job, "delete cookies")


__all__ = ["WebView2CookieMixin"]
