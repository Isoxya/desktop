# -*- coding: utf-8 -*-
"""Page and element screenshots through WebView2 CDP."""

import base64
import os

from webstudio.browser.compat import WebDriverException


class WebView2ScreenshotMixin:

    @staticmethod
    def _write_png(path, result):
        data = result.get("data") if isinstance(result, dict) else None
        if not data:
            raise WebDriverException("The browser returned an empty screenshot.")
        try:
            raw = base64.b64decode(data)
        except Exception as exc:
            raise WebDriverException(
                "The browser returned an unreadable screenshot: %s" % (exc,)) from exc
        target = os.path.abspath(os.path.expanduser(str(path)))
        parent = os.path.dirname(target)
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(target, "wb") as handle:
            handle.write(raw)
        return True

    def save_screenshot(self, path, region="visible"):
        """Capture the visible viewport or the full scrollable page."""
        full = str(region or "visible").strip().lower() in (
            "full", "full page", "full_page", "full-page", "document")

        def job():
            _handle, host = self._resolve_current_main()
            cdp = self._cdp(host)
            params = {"format": "png", "fromSurface": True}
            if full:
                params["captureBeyondViewport"] = True
                try:
                    metrics = cdp.call("Page.getLayoutMetrics")
                    size = (
                        metrics.get("cssContentSize")
                        or metrics.get("contentSize")
                        or {}
                    )
                    width = float(size.get("width") or 0)
                    height = float(size.get("height") or 0)
                    if width > 0 and height > 0:
                        params["clip"] = {
                            "x": 0,
                            "y": 0,
                            "width": width,
                            "height": height,
                            "scale": 1,
                        }
                except Exception:
                    pass
            try:
                result = cdp.call(
                    "Page.captureScreenshot", params, timeout=20.0)
            except Exception as exc:
                raise WebDriverException(
                    "Screenshot failed: %s" % (exc,)) from exc
            return self._write_png(path, result)

        return self._submit(job, "screenshot", timeout=25.0)

    def save_element_screenshot(self, element, path):
        """Capture one element by clipping a page screenshot."""
        element = self._as_element(element)

        def job():
            _handle, host = self._view_main(element._handle, missing="stale")
            try:
                element._run(
                    "var el = wsGet(%s);\n"
                    "try { el.scrollIntoView({block: 'center', inline: 'center'}); }"
                    " catch (e) { el.scrollIntoView(); }\n"
                    "return {ok: true};" % element._token_json(),
                    "scroll element into view")
            except Exception:
                pass
            self.pump_main(0.1)
            rect = element.rect
            try:
                offset = self._js_on(
                    element._handle,
                    "return {ok: {x: window.scrollX || 0, "
                    "y: window.scrollY || 0}};",
                    "element screenshot offset",
                ) or {}
            except Exception:
                offset = {}
            x = float(rect.get("x") or 0) + float(offset.get("x") or 0)
            y = float(rect.get("y") or 0) + float(offset.get("y") or 0)
            width = float(rect.get("width") or 0)
            height = float(rect.get("height") or 0)
            if width <= 0 or height <= 0:
                raise WebDriverException(
                    "The element has no visible area to capture.")
            params = {
                "format": "png",
                "fromSurface": True,
                "captureBeyondViewport": True,
                "clip": {
                    "x": x,
                    "y": y,
                    "width": width,
                    "height": height,
                    "scale": 1,
                },
            }
            try:
                result = self._cdp(host).call(
                    "Page.captureScreenshot", params, timeout=20.0)
            except Exception as exc:
                raise WebDriverException(
                    "Element screenshot failed: %s" % (exc,)) from exc
            return self._write_png(path, result)

        return self._submit(job, "element screenshot", timeout=25.0)


__all__ = ["WebView2ScreenshotMixin"]
